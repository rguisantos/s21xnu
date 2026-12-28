/*
 * The decoder library's test on a Mac (.github/workflows/s21mfc.yml): s21_mfc_decoder.c with a made-up /dev/s21-mfc and made-up private
 * functions of VideoToolbox, but the system's own CoreMedia and CoreVideo. It shows that samples become Annex B, that each
 * frame is given back once, with its own picture or as dropped, and that a stream the kernel leaves goes to software. It does not
 * show that iOS 16.7.16's VideoToolbox takes the library.
 */
#include <CoreMedia/CoreMedia.h>
#include <CoreVideo/CoreVideo.h>
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "s21_mfc_dev.h"
#include "hakios.mfc_stream.h"
#include "hakios.mfc_selftest.h"

/* ---- the made-up device ---- */
static int opens, codec_open, fail_open, fail_unit, damage_unit, verdict;
static uint32_t units;
static const struct mfc_selftest *playing;
static struct mfc_selftest tests[2];

int s21mfc_host_open(const char *path, int flags)
{
	assert(strcmp(path, S21_MFC_DEV) == 0 && (flags & 3) == 2);
	if (fail_open || opens) { errno = fail_open ? fail_open : EBUSY; return -1; }
	opens++;
	return 1000;
}
int s21mfc_host_close(int fd) { assert(fd == 1000 && opens == 1); opens = 0; codec_open = 0; return 0; }
int s21mfc_host_ioctl(int fd, unsigned long request, void *argument)
{
	assert(fd == 1000 && opens == 1);
	if (request == S21_MFC_OPEN) {
		struct s21_mfc_open *o = argument;
		struct mfc_stream_info info;
		assert(o->abi == S21_MFC_ABI && o->header_bytes <= S21_MFC_HEADER_MAX);
		assert(mfc_stream_probe(o->codec, (const uint8_t *)o->header, o->header_bytes, &info) == 0);
		o->verdict = (uint32_t)verdict;
		if (verdict) { return 0; }
		o->width = info.shown_width; o->height = info.shown_height; o->stream_room = 100000;
		playing = &tests[o->codec]; codec_open = 1; units = 0;
		return 0;
	}
	assert(request == S21_MFC_DECODE && codec_open);
	struct s21_mfc_decode *d = argument;
	uint32_t i = units++;
	/* the access unit without its parameter sets: those are in the format; the stream's own bytes otherwise */
	assert(d->bytes >= 5 && memcmp((void *)d->stream, "\0\0\0\1", 4) == 0 && d->y_stride >= 176 && d->uv_stride >= 176);
	assert(((d->flags & S21_MFC_SYNC) != 0) == (i == 0));
	if (fail_unit && i + 1 == (uint32_t)fail_unit) { errno = EIO; return -1; }
	d->shown = 1; d->shown_tag = d->tag;
	if (damage_unit && i + 1 >= (uint32_t)damage_unit) { d->shown_damaged = 1; return 0; }
	for (int r = 0; r < 144; r++) { memset((uint8_t *)d->y + r * d->y_stride, 50 + (int)i, 176); }
	for (int r = 0; r < 72; r++) { memset((uint8_t *)d->uv + r * d->uv_stride, 150 + (int)i, 176); }
	return 0;
}

/* ---- the made-up VideoToolbox ---- */
struct object { const void *const *vtable; void *storage; };
static CVPixelBufferPoolRef pool;
static OSStatus (*makers[2])(uint32_t, CFAllocatorRef, void **);
static int emitted[6], dropped[6], errors[6];

CFTypeID s21mfc_host_VTVideoDecoderGetClassID(void) { return 42; }
void *s21mfc_host_VTVideoDecoderGetCMBaseObject(void *decoder) { return decoder; }
void *s21mfc_host_CMBaseObjectGetDerivedStorage(void *object) { return ((struct object *)object)->storage; }
OSStatus s21mfc_host_CMDerivedObjectCreate(CFAllocatorRef a, const void *vtable, CFTypeID c, void **out)
{
	struct object *o = calloc(1, sizeof(*o));
	const struct { uint64_t version; size_t bytes; } *base = ((const void *const *)vtable)[1];
	(void)a; assert(c == 42 && base->version == 1);
	o->vtable = vtable; o->storage = malloc(base->bytes); memset(o->storage, 0xa5, base->bytes); *out = o;
	return 0;
}
OSStatus s21mfc_host_VTDecoderSessionSetPixelBufferAttributes(void *session, CFDictionaryRef attributes)
{
	assert(session == &pool);
	if (pool) { CVPixelBufferPoolRelease(pool); pool = NULL; }
	return CVPixelBufferPoolCreate(NULL, NULL, attributes, &pool);
}
CVPixelBufferPoolRef s21mfc_host_VTDecoderSessionGetPixelBufferPool(void *session) { assert(session == &pool); return pool; }
OSStatus s21mfc_host_VTDecoderSessionEmitDecodedFrame(void *session, void *frame, OSStatus status, uint32_t flags, CVImageBufferRef image)
{
	long i = (long)frame - 1;
	assert(session == &pool && i >= 0 && i < 6);
	if (status != noErr) { assert(image == NULL); errors[i]++; return 0; }
	if (image == NULL) { assert(flags == 2); dropped[i]++; return 0; }
	CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
	assert(((uint8_t *)CVPixelBufferGetBaseAddressOfPlane(image, 0))[1000] == 50 + i && ((uint8_t *)CVPixelBufferGetBaseAddressOfPlane(image, 1))[10] == 150 + i);
	CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
	emitted[i]++;
	return 0;
}
OSStatus s21mfc_host_VTRegisterVideoDecoderWithInfo(uint32_t codec, CFDictionaryRef info, OSStatus (*create)(uint32_t, CFAllocatorRef, void **))
{
	assert(CFDictionaryGetCount(info) == 3);
	makers[codec == 'hvc1'] = create;
	return 0;
}

struct decoder_class {
	uint64_t version;
	OSStatus (*start)(void *, void *, CMVideoFormatDescriptionRef);
	OSStatus (*decode)(void *, void *, CMSampleBufferRef, uint32_t, uint32_t *);
	void *copy, *set, *serial;
	Boolean (*can)(void *, CMFormatDescriptionRef);
	OSStatus (*finish)(void *);
};
struct base_class { uint64_t version; size_t bytes; void *equal, *invalidate; void (*finalize)(void *); };

/* the next NAL unit of an Annex B stream */
static bool next_nal(const uint8_t *p, size_t n, size_t *at, const uint8_t **nal, size_t *bytes) { return mfc_annexb_next(p, n, at, nal, bytes); }

static CMVideoFormatDescriptionRef format_of(uint32_t codec)
{
	const uint8_t *set[8], *nal; size_t size[8], count = 0, at = 0, n;
	CMVideoFormatDescriptionRef f = NULL;
	while (next_nal(tests[codec].stream, mfc_selftest_header_bytes(codec), &at, &nal, &n) && count < 8) {
		uint32_t type = codec ? (nal[0] >> 1) & 63 : nal[0] & 31;
		if (codec ? (type >= 32 && type <= 34) : (type == 7 || type == 8)) { set[count] = nal; size[count++] = n; }
	}
	OSStatus e = codec ? CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, count, set, size, 4, NULL, &f)
	    : CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, count, set, size, 4, &f);
	if (e != 0) { printf("format %u: %d\n", codec, (int)e); exit(1); }
	return f;
}
static CMSampleBufferRef sample_of(uint32_t codec, CMVideoFormatDescriptionRef f, uint32_t i, bool cut)
{
	const struct mfc_selftest *t = &tests[codec];
	const uint8_t *unit = t->stream + t->units[i], *nal;
	size_t bytes = t->units[i + 1] - t->units[i], at = 0, n, out = 0;
	uint8_t *buffer = malloc(bytes * 2 + 64);
	CMBlockBufferRef block; CMSampleBufferRef s;
	while (next_nal(unit, bytes, &at, &nal, &n)) {
		uint32_t type = codec ? (nal[0] >> 1) & 63 : nal[0] & 31;
		if (codec ? type >= 32 && type <= 34 : type == 7 || type == 8) { continue; }
		buffer[out++] = (uint8_t)(n >> 24); buffer[out++] = (uint8_t)(n >> 16); buffer[out++] = (uint8_t)(n >> 8); buffer[out++] = (uint8_t)n;
		memcpy(buffer + out, nal, n); out += n;
	}
	if (cut) { out -= 3; }
	assert(CMBlockBufferCreateWithMemoryBlock(NULL, buffer, out, kCFAllocatorMalloc, NULL, 0, out, 0, &block) == 0);
	CMSampleTimingInfo when = { CMTimeMake(1, 30), CMTimeMake(i, 30), kCMTimeInvalid };
	assert(CMSampleBufferCreateReady(NULL, block, f, 1, 1, &when, 1, &out, &s) == 0);
	CFRelease(block);
	return s;
}
static void clean(void) { memset(emitted, 0, sizeof(emitted)); memset(dropped, 0, sizeof(dropped)); memset(errors, 0, sizeof(errors)); }

/* a session over a test stream; what startSession said */
static OSStatus film(uint32_t codec, int cut_at)
{
	CMVideoFormatDescriptionRef f = format_of(codec);
	void *object = NULL;
	OSStatus e = makers[codec](codec ? 'hvc1' : 'avc1', NULL, &object);
	clean();
	if (e != 0) { CFRelease(f); return e; }
	const struct object *o = object;
	const struct base_class *base = o->vtable[1];
	const struct decoder_class *c = o->vtable[2];
	e = c->start(object, &pool, f);
	for (uint32_t i = 0; e == 0 && i < 6; i++) {
		CMSampleBufferRef s = sample_of(codec, f, i, cut_at == (int)i + 1);
		uint32_t info = 0;
		assert(c->decode(object, (void *)(long)(i + 1), s, 0, &info) == 0);
		if (i == 0) { assert(c->finish(object) == 0); }         /* AVPlayer does this: the session goes on */
		CFRelease(s);
	}
	if (e == 0) { assert(c->finish(object) == 0); for (int i = 0; i < 6; i++) { assert(emitted[i] + dropped[i] + errors[i] == 1); } }
	base->finalize(object);
	assert(opens == 0);
	free(o->storage); free(object); CFRelease(f);
	return e;
}
static int sum(const int *a) { int n = 0; for (int i = 0; i < 6; i++) { n += a[i]; } return n; }

int main(void)
{
	tests[0] = mfc_selftest_of(0); tests[1] = mfc_selftest_of(1);
	for (int i = 0; i < 50 && (makers[0] == NULL || makers[1] == NULL); i++) { usleep(100000); }
	assert(makers[0] && makers[1]);
	for (uint32_t codec = 0; codec < 2; codec++) { assert(film(codec, 0) == 0 && sum(emitted) == 6); }
	printf("ok both codecs: six pictures each, in order\n");
	damage_unit = 3; assert(film(0, 0) == 0 && sum(emitted) == 2 && sum(dropped) == 4); damage_unit = 0;
	printf("ok damaged pictures are dropped\n");
	fail_open = ENXIO; assert(film(0, 0) == -12906); fail_open = EBUSY; assert(film(0, 0) == -12906); fail_open = 0;
	verdict = 1; assert(film(1, 0) == -12906); verdict = 0;
	printf("ok software when the block is not to be had\n");
	fail_unit = 3; assert(film(0, 0) == 0 && sum(emitted) == 2 && sum(errors) == 4); fail_unit = 0;
	assert(film(0, 0) == 0 && sum(emitted) == 6);
	fail_unit = 1; assert(film(0, 0) == 0 && sum(errors) == 6); fail_unit = 0;
	assert(film(0, 0) == -12906);
	printf("ok a session that dies, and none taken after one that never gave a picture\n");
	return 0;
}
