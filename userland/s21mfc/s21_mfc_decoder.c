/*
 * SPDX-License-Identifier: MIT-0
 *
 * libs21mfc.dylib: the Exynos 2100's H.264 and HEVC decoder for iOS 16's VideoToolbox. The kernel puts it in mediaserverd, which
 * decodes for every app (patch 0262, boot-arg s21mfc=5); what it talks to is /dev/s21-mfc (s21_mfc_dev.h, patch 0260).
 *
 * From the Scion Project's tools/ios27/video/mfc27.c (scion-kernel 00d42ed413d2, MIT-0; xnu/patches/THIRD_PARTY_SCION.md), which is their
 * iOS 16.5 decoder brought to iOS 27. Changed here: the program is mediaserverd again; the pictures are the kernel's and it copies each
 * into a frame of VideoToolbox's pool, so there are no surfaces for the block, no slots and no drain; the registration waits for the
 * device; lines go to the kernel's log.
 *
 * To VideoToolbox it is one more decoder for 'avc1' and one for 'hvc1', marked as hardware, which puts them before the software
 * ones. Those stay behind it: whatever the block cannot do is found when a session starts and answered with "could not find a
 * decoder", on which VideoToolbox goes on to software. That is: no device, a block that failed its test, another client, more than
 * 8 bits, not 4:2:0, fields, too large, or the kernel's reader and the firmware disagreeing. HEVC pictures that lean on ones
 * before the point where decoding began are dropped (hakios.mfc_nal.h).
 *
 * The private interface (class layouts, function names) is the one the Scion Project read from iOS 16.5's own decoders. Every
 * function is looked up by name; when one is missing nothing is registered. Not run on iOS 16.7.16 yet.
 */
#include <CoreFoundation/CoreFoundation.h>
#include <CoreMedia/CoreMedia.h>
#include <CoreVideo/CoreVideo.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <sys/ioctl.h>
#include <unistd.h>
#ifndef S21MFC_HOST
#include <IOKit/IOKitLib.h>
#endif

#include "s21_mfc_dev.h"
#include "hakios.mfc_nal.h"
#include "mfc27_frames.h"

#ifdef S21MFC_HOST              /* the test on a Mac (host_test.m): its own program, a made-up device */
#define PROGRAM                 "host_test"
int s21mfc_host_open(const char *path, int flags);
int s21mfc_host_ioctl(int fd, unsigned long request, void *argument);
int s21mfc_host_close(int fd);
#define dev_open                s21mfc_host_open
#define dev_ioctl               s21mfc_host_ioctl
#define dev_close               s21mfc_host_close
#define dev_there()             true
#else
#define PROGRAM                 "mediaserverd"
#define dev_open                open
#define dev_ioctl               ioctl
#define dev_close               close
#define dev_there()             (access(S21_MFC_DEV, F_OK) == 0)
#endif
#define ERR_COULD_NOT_FIND      (-12906)        /* kVTCouldNotFindVideoDecoderErr */
#define ERR_BAD_DATA            (-12909)        /* kVTVideoDecoderBadDataErr */
#define ERR_MALFUNCTION         (-12911)        /* kVTVideoDecoderMalfunctionErr */
#define INFO_ASYNCHRONOUS       1u              /* kVTDecodeInfo_Asynchronous */
#define INFO_DROPPED            2u              /* kVTDecodeInfo_FrameDropped */
#define PENDING_MAX             64

/* VideoToolbox's and CoreMedia's private functions: looked up, none of them is in the SDK's stubs (register_decoders) */
static CFTypeID (*VTVideoDecoderGetClassID_)(void);
static void *(*VTVideoDecoderGetCMBaseObject_)(void *decoder);
static OSStatus (*VTDecoderSessionSetPixelBufferAttributes_)(void *session, CFDictionaryRef attributes);
static CVPixelBufferPoolRef (*VTDecoderSessionGetPixelBufferPool_)(void *session);
static OSStatus (*VTDecoderSessionEmitDecodedFrame_)(void *session, void *frame, OSStatus status, uint32_t infoFlags, CVImageBufferRef image);
static OSStatus (*VTRegisterVideoDecoderWithInfo_)(uint32_t codec, CFDictionaryRef info, OSStatus (*create)(uint32_t, CFAllocatorRef, void **));
static OSStatus (*CMDerivedObjectCreate_)(CFAllocatorRef allocator, const void *vtable, CFTypeID classID, void **out);
static void *(*CMBaseObjectGetDerivedStorage_)(void *object);

struct mfc_decoder {
	int fd;                         /* -1 until the session starts */
	uint32_t codec;                 /* S21_MFC_H264 or _HEVC, from the decoder VideoToolbox made */
	struct mfc_au_gate gate;        /* which HEVC RASL pictures are withheld from the block (hakios.mfc_nal.h) */
	void *session;
	int length_size;
	uint8_t *header;                /* the parameter sets, Annex B */
	size_t header_bytes;
	bool opened;                    /* the kernel has a session */
	bool failed;                    /* the session cannot go on: every frame from here is an error */
	int32_t width, height;
	uint32_t stream_room;
	CFTypeRef matrix, primaries, transfer;
	struct mfc27_held held;         /* the last pictures given out, kept a while (mfc27_frames.h) */
	CVPixelBufferRef spare;         /* a frame from VideoToolbox's pool that nothing was copied into */
	uint32_t next_tag;
	void *pending[PENDING_MAX];     /* frameRefCons not yet shown, by tag % PENDING_MAX */
	bool pending_set[PENDING_MAX];
	uint8_t *stream;
	size_t stream_bytes;
	uint32_t n_in, n_out, n_dropped;
};

/* a session died before its first picture: so that the next does not go the same way, no more are taken in this process */
static bool no_more;

static void say(const char *format, ...) __attribute__((format(printf, 1, 2)));

static void
say(const char *format, ...)
{
	char line[200];
	va_list ap;
	int n = snprintf(line, sizeof(line), "mfc: S21MFC %s: ", PROGRAM);

	va_start(ap, format);
	vsnprintf(line + n, sizeof(line) - (size_t)n, format, ap);
	va_end(ap);
	fprintf(stderr, "%s\n", line);
#ifndef S21MFC_HOST
	/* the kernel's log, by SweetMali's log selector (shim/s21_iokit.h: S21_LOG) */
	io_service_t service = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("SweetMali"));
	io_connect_t connection = IO_OBJECT_NULL;

	if (service == IO_OBJECT_NULL) {
		return;
	}
	if (IOServiceOpen(service, mach_task_self(), 0, &connection) == KERN_SUCCESS) {
		IOConnectCallMethod(connection, 5, NULL, 0, line, strlen(line), NULL, NULL, NULL, NULL);
		IOServiceClose(connection);
	}
	IOObjectRelease(service);
#endif
}

static struct mfc_decoder *
storage(void *decoder)
{
	return CMBaseObjectGetDerivedStorage_(VTVideoDecoderGetCMBaseObject_(decoder));
}

/* one NAL unit after an Annex B start code; false when there is no memory for it (the buffer is then gone) */
static bool
append(uint8_t **to, size_t *at, size_t *room, const uint8_t *from, size_t bytes)
{
	static const uint8_t start[4] = { 0, 0, 0, 1 };

	if (*at + bytes + 4 > *room) {
		*room = (*at + bytes + 4) * 2;
		*to = reallocf(*to, *room);
		if (*to == NULL) {
			*room = 0;
			return false;
		}
	}
	memcpy(*to + *at, start, 4);
	memcpy(*to + *at + 4, from, bytes);
	*at += bytes + 4;
	return true;
}

static const char *
verdict_text(uint32_t verdict)
{
	/* enum mfc_verdict of drivers/media/mfc/hakios.mfc_stream.h, in its order */
	static const char *const text[] = { "taken", "more than 8 bits a sample", "not 4:2:0", "too large a picture",
		"a session does not fit the block's memory", "a crop at the top or left", "fields may follow",
		"its frames would take too much memory" };

	if (verdict == S21_MFC_LEAVE_CODEC) {
		return "the block did not pass this codec's test at boot";
	}
	return verdict < sizeof(text) / sizeof(text[0]) ? text[verdict] : "a verdict this library does not know";
}

/* a session in the kernel for the header: true with *o filled; false with the reason said (the stream is software's) */
static bool
open_block(struct mfc_decoder *d, struct s21_mfc_open *o)
{
	memset(o, 0, sizeof(*o));
	o->abi = S21_MFC_ABI;
	o->codec = d->codec;
	o->header = (uint64_t)(uintptr_t)d->header;
	o->header_bytes = (uint32_t)d->header_bytes;
	if (dev_ioctl(d->fd, S21_MFC_OPEN, o) != 0) {
		say("the block does not take the stream (errno %d): software", errno);
		return false;
	}
	if (o->verdict != 0) {
		say("the stream is left to software: %s", verdict_text(o->verdict));
		return false;
	}
	d->opened = true;
	d->stream_room = o->stream_room;
	mfc_au_gate_start(&d->gate);
	return true;
}

static void
close_block(struct mfc_decoder *d)
{
	if (d->spare != NULL) {
		CVPixelBufferRelease(d->spare);
		d->spare = NULL;
	}
	if (d->fd >= 0) {
		dev_close(d->fd);       /* the kernel ends the session */
		d->fd = -1;
	}
	d->opened = false;
}

/* a frame of VideoToolbox's pool to copy a picture into (the spare one first); NULL when there is none to be had */
static CVPixelBufferRef
frame_from_pool(struct mfc_decoder *d)
{
	CVPixelBufferPoolRef pool;
	CVPixelBufferRef image = d->spare;

	d->spare = NULL;
	if (image != NULL) {
		return image;
	}
	pool = VTDecoderSessionGetPixelBufferPool_(d->session);
	if (pool == NULL || CVPixelBufferPoolCreatePixelBuffer(NULL, pool, &image) != kCVReturnSuccess) {
		return NULL;
	}
	if (CVPixelBufferGetPlaneCount(image) != 2 || (int32_t)CVPixelBufferGetWidth(image) != d->width ||
	    (int32_t)CVPixelBufferGetHeight(image) != d->height) {
		CVPixelBufferRelease(image);
		return NULL;
	}
	return image;
}

static CFNumberRef
number(int32_t value)
{
	return CFNumberCreate(NULL, kCFNumberSInt32Type, &value);
}

static OSStatus
start_session(void *decoder, void *session, CMVideoFormatDescriptionRef format)
{
	struct mfc_decoder *d = storage(decoder);
	CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(format);
	struct s21_mfc_open o;
	size_t count = 0, room = 0;
	const uint8_t *set;
	size_t bytes;
	/* the two calls have one shape; HEVC's gives the VPS, the SPS and the PPS (and any SEI the description carries) */
	OSStatus (*const sets)(CMFormatDescriptionRef, size_t, const uint8_t **, size_t *, size_t *, int *) =
	    d->codec == S21_MFC_HEVC ? CMVideoFormatDescriptionGetHEVCParameterSetAtIndex : CMVideoFormatDescriptionGetH264ParameterSetAtIndex;

	d->session = session;
	if (sets(format, 0, NULL, NULL, &count, &d->length_size) != noErr || count == 0 || d->length_size < 1 || d->length_size > 4) {
		say("no parameter sets in the format: software");
		return ERR_COULD_NOT_FIND;
	}
	for (size_t i = 0; i < count; i++) {
		if (sets(format, i, &set, &bytes, NULL, NULL) != noErr || !append(&d->header, &d->header_bytes, &room, set, bytes)) {
			return ERR_COULD_NOT_FIND;
		}
	}
	d->fd = dev_open(S21_MFC_DEV, O_RDWR | O_CLOEXEC);
	if (d->fd < 0) {
		say("%s: %s: software", S21_MFC_DEV, errno == EBUSY ? "another session has the block" : errno == ENXIO ?
		    "the block is not up yet, or failed its test" : strerror(errno));
		return ERR_COULD_NOT_FIND;
	}
	if (!open_block(d, &o)) {
		close_block(d);
		return ERR_COULD_NOT_FIND;
	}
	if ((int32_t)o.width != size.width || (int32_t)o.height != size.height) {
		say("the stream's picture is %ux%u, its format says %dx%d: software", o.width, o.height, size.width, size.height);
		close_block(d);
		return ERR_COULD_NOT_FIND;
	}
	d->width = size.width;
	d->height = size.height;

	CFBooleanRef full = CMFormatDescriptionGetExtension(format, kCMFormatDescriptionExtension_FullRangeVideo);
	int32_t pixel = (full != NULL && CFGetTypeID(full) == CFBooleanGetTypeID() && CFBooleanGetValue(full)) ?
	    kCVPixelFormatType_420YpCbCr8BiPlanarFullRange : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;

#define KEEP(to, key) do { CFTypeRef v = CMFormatDescriptionGetExtension(format, key); d->to = v != NULL ? CFRetain(v) : NULL; } while (0)
	KEEP(matrix, kCMFormatDescriptionExtension_YCbCrMatrix);
	KEEP(primaries, kCMFormatDescriptionExtension_ColorPrimaries);
	KEEP(transfer, kCMFormatDescriptionExtension_TransferFunction);
#undef KEEP
	/* what the client gets: ordinary surfaces of VideoToolbox's pool */
	CFNumberRef pixel_n = number(pixel), width_n = number(size.width), height_n = number(size.height);
	CFDictionaryRef plain = CFDictionaryCreate(NULL, NULL, NULL, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
	const void *keys[] = { kCVPixelBufferPixelFormatTypeKey, kCVPixelBufferWidthKey, kCVPixelBufferHeightKey, kCVPixelBufferIOSurfacePropertiesKey };
	const void *values[] = { pixel_n, width_n, height_n, plain };
	CFDictionaryRef shown = CFDictionaryCreate(NULL, keys, values, 4, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
	OSStatus status = VTDecoderSessionSetPixelBufferAttributes_(session, shown);

	CFRelease(shown);
	CFRelease(plain);
	CFRelease(pixel_n);
	CFRelease(width_n);
	CFRelease(height_n);
	if (status != noErr) {
		say("VideoToolbox does not take the frames' attributes (%d): software", (int)status);
		close_block(d);
		return ERR_COULD_NOT_FIND;
	}
	d->held.count = mfc27_held_count((uint32_t)size.width, (uint32_t)size.height);
	say("%s %dx%d goes to the block: %zu parameter sets, %u pictures held", d->codec == S21_MFC_HEVC ? "HEVC" : "H.264", size.width,
	    size.height, count, d->held.count);
	return noErr;
}

/* a picture, or a dropped one (NULL), goes back to VideoToolbox: its frameRefCon by its tag. `image` is taken over. */
static void
emit(struct mfc_decoder *d, uint32_t tag, CVPixelBufferRef image)
{
	uint32_t i = tag % PENDING_MAX;

	if (!d->pending_set[i]) {
		if (image != NULL) {
			CVPixelBufferRelease(image);
		}
		return;
	}
	d->pending_set[i] = false;
	if (image == NULL) {
		d->n_dropped++;
		mfc_au_gate_fault(&d->gate);    /* what leans on this one is not sound until the next sync frame */
		VTDecoderSessionEmitDecodedFrame_(d->session, d->pending[i], noErr, INFO_DROPPED, NULL);
		return;
	}
	if (d->matrix != NULL) {
		CVBufferSetAttachment(image, kCVImageBufferYCbCrMatrixKey, d->matrix, kCVAttachmentMode_ShouldPropagate);
	}
	if (d->primaries != NULL) {
		CVBufferSetAttachment(image, kCVImageBufferColorPrimariesKey, d->primaries, kCVAttachmentMode_ShouldPropagate);
	}
	if (d->transfer != NULL) {
		CVBufferSetAttachment(image, kCVImageBufferTransferFunctionKey, d->transfer, kCVAttachmentMode_ShouldPropagate);
	}
	d->n_out++;
	VTDecoderSessionEmitDecodedFrame_(d->session, d->pending[i], noErr, 0, image);
	/*
	 * The picture crosses to the client's process after this returns, and nothing here says when it is done with: released
	 * now, the pool gives it out again and a later picture overwrites it (seen on the phone on iOS 16.5: frame 0 with frame
	 * 1's picture). So the last ones stay held (mfc27_frames.h).
	 */
	image = mfc27_hold(&d->held, image);
	if (image != NULL) {
		CVPixelBufferRelease(image);
	}
}

/*
 * One access unit to the block, and the picture it decodes to into a frame of VideoToolbox's pool. noErr; ERR_BAD_DATA (this access
 * unit is not decoded: it is dropped, the session goes on); ERR_MALFUNCTION (the session cannot go on).
 */
static OSStatus
decode_unit(struct mfc_decoder *d, const uint8_t *stream, size_t bytes, uint32_t tag, bool sync)
{
	struct s21_mfc_decode request;
	CVPixelBufferRef image = frame_from_pool(d);
	int why = 0;

	if (image == NULL || CVPixelBufferLockBaseAddress(image, 0) != kCVReturnSuccess) {
		say("no frame of VideoToolbox's to copy a picture into");
		d->spare = image;
		return ERR_MALFUNCTION;
	}
	memset(&request, 0, sizeof(request));
	request.stream = (uint64_t)(uintptr_t)stream;
	request.bytes = (uint32_t)bytes;
	request.tag = tag;
	request.flags = sync ? S21_MFC_SYNC : 0;
	request.y = (uint64_t)(uintptr_t)CVPixelBufferGetBaseAddressOfPlane(image, 0);
	request.uv = (uint64_t)(uintptr_t)CVPixelBufferGetBaseAddressOfPlane(image, 1);
	request.y_stride = (uint32_t)CVPixelBufferGetBytesPerRowOfPlane(image, 0);
	request.uv_stride = (uint32_t)CVPixelBufferGetBytesPerRowOfPlane(image, 1);
	if (dev_ioctl(d->fd, S21_MFC_DECODE, &request) != 0) {
		why = errno;
	}
	CVPixelBufferUnlockBaseAddress(image, 0);
	if (why == 0 && request.shown && !request.shown_damaged) {
		emit(d, request.shown_tag, image);
		return noErr;
	}
	d->spare = image;               /* nothing was copied into it: the next access unit's */
	if (why == EBADMSG || why == EFBIG) {
		return ERR_BAD_DATA;    /* the kernel marks what leans on it damaged, until the next sync frame */
	}
	if (why != 0) {
		say("a decode fails (errno %d): the session is over", why);
		return ERR_MALFUNCTION;
	}
	if (request.shown) {
		emit(d, request.shown_tag, NULL);
	}
	return noErr;
}

static OSStatus
decode_frame(void *decoder, void *frame, CMSampleBufferRef sample, uint32_t flags, uint32_t *info)
{
	struct mfc_decoder *d = storage(decoder);
	CMBlockBufferRef block = CMSampleBufferGetDataBuffer(sample);
	size_t total = block != NULL ? CMBlockBufferGetDataLength(block) : 0, at = 0, out = 0, room = d->stream_bytes;
	uint8_t *source = malloc(total + 1);
	bool idr = false, whole = true;
	uint32_t au = 0;
	OSStatus status;

	(void)flags;
	if (info != NULL) {
		*info = INFO_ASYNCHRONOUS;      /* a frame may come after this returns */
	}
	if (d->failed || source == NULL || block == NULL || CMBlockBufferCopyDataBytes(block, 0, total, source) != kCMBlockBufferNoErr) {
		free(source);
		VTDecoderSessionEmitDecodedFrame_(d->session, frame, d->failed ? ERR_MALFUNCTION : ERR_BAD_DATA, 0, NULL);
		return noErr;
	}
	/* length-prefixed NAL units to Annex B; a sync frame's slice (H.264 IDR; HEVC IDR, BLA, CRA) makes the access unit one a session can start at */
	while (at + (size_t)d->length_size <= total) {
		size_t unit = 0;

		for (int i = 0; i < d->length_size; i++) {
			unit = (unit << 8) | source[at + (size_t)i];
		}
		at += (size_t)d->length_size;
		if (unit > total - at) {
			whole = false;
			break;
		}
		if (unit > 0) {
			au |= mfc_nal_flags(d->codec, source[at]);
		}
		if (!append(&d->stream, &out, &room, source + at, unit)) {
			break;
		}
		at += unit;
	}
	d->stream_bytes = room;
	free(source);
	idr = (au & MFC_AU_SYNC) != 0;
	if (d->stream == NULL || out == 0) {
		/* nothing to decode in it (or no memory for it): this one is an error, the session goes on */
		VTDecoderSessionEmitDecodedFrame_(d->session, frame, ERR_BAD_DATA, 0, NULL);
		return noErr;
	}
	{
		/* the picture's time, by which the gate tells a seek from a stream that goes on (hakios.mfc_nal.h) */
		const CMTime when = CMSampleBufferGetPresentationTimeStamp(sample);
		const bool known = (when.flags & kCMTimeFlags_Valid) != 0 && when.timescale > 0;

		mfc_au_gate_stamp(&d->gate, au, known, known ? (int64_t)((double)when.value * 1000000.0 / when.timescale) : 0);
	}
	if (!mfc_au_gate_take(&d->gate, au)) {
		/* HEVC: a RASL picture after the CRA or BLA picture this session began at or a seek landed on (or after an error): its references are gone */
		d->n_dropped++;
		VTDecoderSessionEmitDecodedFrame_(d->session, frame, noErr, INFO_DROPPED, NULL);
		return noErr;
	}
	uint32_t tag = d->next_tag++ & 0x7FFFFFFF, slot = tag % PENDING_MAX;

	if (d->pending_set[slot]) {
		/* the block shows every frame within its few buffers: this cannot be, but VideoToolbox must hear about each */
		d->n_dropped++;
		VTDecoderSessionEmitDecodedFrame_(d->session, d->pending[slot], noErr, INFO_DROPPED, NULL);
	}
	d->pending[slot] = frame;
	d->pending_set[slot] = true;
	d->n_in++;
	/* an access unit that is not whole, or larger than a raw picture, goes to the kernel all the same: it answers EFBIG or the firmware refuses it, and marks what follows */
	status = decode_unit(d, d->stream, whole ? out : (size_t)d->stream_room + 1, tag, idr);
	if (status == ERR_MALFUNCTION) {
		d->failed = true;
		no_more = no_more || d->n_out == 0;
		d->pending_set[slot] = false;
		VTDecoderSessionEmitDecodedFrame_(d->session, frame, ERR_MALFUNCTION, 0, NULL);
	} else if (status != noErr) {
		emit(d, tag, NULL);     /* dropped: no picture */
	}
	return noErr;
}

static OSStatus
finish_delayed(void *decoder)
{
	struct mfc_decoder *d = storage(decoder);

	/*
	 * Every picture comes back at the call that decoded it (decoding order: the kernel asks the firmware for it), so as a rule nothing
	 * waits here. AVPlayer asks for the delayed frames after a film's first picture: the session goes on. What the block never showed
	 * comes back as dropped.
	 */
	for (int i = 0; i < PENDING_MAX; i++) {
		if (d->pending_set[i]) {
			d->pending_set[i] = false;
			d->n_dropped++;
			VTDecoderSessionEmitDecodedFrame_(d->session, d->pending[i], noErr, INFO_DROPPED, NULL);
		}
	}
	return noErr;
}

static Boolean
can_accept(void *decoder, CMFormatDescriptionRef format)
{
	(void)decoder, (void)format;
	return false;           /* a new format is a new session (the block's instance is sized for one stream) */
}

static OSStatus
copy_supported(void *decoder, CFDictionaryRef *out)
{
	(void)decoder;
	*out = CFDictionaryCreate(NULL, NULL, NULL, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
	return noErr;
}

static void
finalize(void *object)
{
	struct mfc_decoder *d = CMBaseObjectGetDerivedStorage_(object);

	if (d->fd >= 0) {
		say("the session ends: %u access units in, %u frames out, %u dropped%s", d->n_in, d->n_out, d->n_dropped,
		    d->failed ? "; it had failed" : "");
	}
	for (unsigned i = 0; i < MFC27_HELD_MOST; i++) {
		if (d->held.frame[i] != NULL) {
			CVPixelBufferRelease(d->held.frame[i]);
		}
	}
	close_block(d);
	free(d->header);
	free(d->stream);
	if (d->matrix != NULL) {
		CFRelease(d->matrix);
	}
	if (d->primaries != NULL) {
		CFRelease(d->primaries);
	}
	if (d->transfer != NULL) {
		CFRelease(d->transfer);
	}
}

static const struct {
	uint64_t version;
	size_t storage;
	void *equal, *invalidate;
	void (*finalize)(void *);
	void *copy_description, *copy_property, *set_property, *barrier, *protocol;
} base_class = { 1, sizeof(struct mfc_decoder), NULL, NULL, finalize, NULL, NULL, NULL, NULL, NULL };

static const struct {
	uint64_t version;
	OSStatus (*start)(void *, void *, CMVideoFormatDescriptionRef);
	OSStatus (*decode)(void *, void *, CMSampleBufferRef, uint32_t, uint32_t *);
	OSStatus (*copy_supported)(void *, CFDictionaryRef *);
	void *set_properties, *copy_serializable;
	Boolean (*can_accept)(void *, CMFormatDescriptionRef);
	OSStatus (*finish)(void *);
	void *later[4];
} decoder_class = { 3, start_session, decode_frame, copy_supported, NULL, NULL, can_accept, finish_delayed, { NULL, NULL, NULL, NULL } };

static const struct { void *zero; const void *base, *derived; } vtable = { NULL, &base_class, &decoder_class };

/* a decoder object, which costs nothing: the device is opened when a session starts, so that a decoder made and never used holds nothing */
static OSStatus
create(uint32_t codec, CFAllocatorRef allocator, void **out)
{
	void *object = NULL;
	OSStatus status;

	if ((codec != 'avc1' && codec != 'hvc1') || no_more) {
		return ERR_COULD_NOT_FIND;      /* VideoToolbox goes on to the software decoder */
	}
	status = CMDerivedObjectCreate_(allocator, &vtable, VTVideoDecoderGetClassID_(), &object);
	if (status != noErr) {
		return status;
	}
	struct mfc_decoder *d = CMBaseObjectGetDerivedStorage_(object);

	memset(d, 0, sizeof(*d));
	d->fd = -1;
	d->codec = codec == 'hvc1' ? S21_MFC_HEVC : S21_MFC_H264;
	*out = object;
	return noErr;
}

static void
register_decoders(void)
{
	void *vt = dlopen("/System/Library/Frameworks/VideoToolbox.framework/VideoToolbox", RTLD_NOW | RTLD_GLOBAL);
	void *cm = dlopen("/System/Library/Frameworks/CoreMedia.framework/CoreMedia", RTLD_NOW | RTLD_GLOBAL);

	if (vt == NULL || cm == NULL) {
		say("no VideoToolbox or CoreMedia: nothing registered");
		return;
	}
#ifdef S21MFC_HOST
#define LOOK(from, name) (name##_ = dlsym(RTLD_DEFAULT, "s21mfc_host_" #name))
#else
#define LOOK(from, name) (name##_ = dlsym(from, #name))
#endif
	if (!LOOK(vt, VTVideoDecoderGetClassID) || !LOOK(vt, VTVideoDecoderGetCMBaseObject) || !LOOK(vt, VTDecoderSessionSetPixelBufferAttributes) ||
	    !LOOK(vt, VTDecoderSessionGetPixelBufferPool) || !LOOK(vt, VTDecoderSessionEmitDecodedFrame) || !LOOK(vt, VTRegisterVideoDecoderWithInfo) ||
	    !LOOK(cm, CMDerivedObjectCreate) || !LOOK(cm, CMBaseObjectGetDerivedStorage)) {
		say("something of VideoToolbox's is not where it was: the hardware decoder is not registered, video stays in software");
		return;
	}
#undef LOOK
	/* the keys by their values */
	const void *keys[] = { CFSTR("DecoderID"), CFSTR("DecoderName"), CFSTR("VTIsHardwareAccelerated") };
	static const struct { uint32_t codec; CFStringRef id, name; } decoders[] = {
		{ 'avc1', CFSTR("s21xnu.videodecoder.avc.exynos-mfc"), CFSTR("H.264 (Exynos MFC)") },
		{ 'hvc1', CFSTR("s21xnu.videodecoder.hevc.exynos-mfc"), CFSTR("HEVC (Exynos MFC)") },
	};
	OSStatus status[2];

	for (unsigned i = 0; i < 2; i++) {
		const void *values[] = { decoders[i].id, decoders[i].name, kCFBooleanTrue };
		CFDictionaryRef info = CFDictionaryCreate(NULL, keys, values, 3, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);

		status[i] = VTRegisterVideoDecoderWithInfo_(decoders[i].codec, info, create);
		CFRelease(info);
	}
	say("decoders registered for avc1 (%d) and hvc1 (%d)", (int)status[0], (int)status[1]);
}

/* the kernel makes the node when the root is mounted: before this program as a rule, but nothing promises it */
static void *
wait_for_device(void *unused)
{
	for (int i = 0; i < 60; i++) {
		if (dev_there()) {
			register_decoders();
			return unused;
		}
		sleep(1);
	}
	say("no " S21_MFC_DEV ": nothing registered");
	return unused;
}

__attribute__((constructor))
static void
s21mfc_init(void)
{
	const char *name = getprogname();
	pthread_t waiter;

	if (name == NULL || strcmp(name, PROGRAM) != 0) {
		return;
	}
	if (pthread_create(&waiter, NULL, wait_for_device, NULL) == 0) {
		pthread_detach(waiter);
	}
}
