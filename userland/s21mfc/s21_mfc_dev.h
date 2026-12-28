/*
 * /dev/s21-mfc: the Exynos 2100's H.264 and HEVC decoder for mediaserverd (kernel: bsd/dev/s21_mfc.c, patch 0260, boot-arg
 * s21mfc=5; library: userland/s21mfc/s21_mfc_decoder.c). The node is there from boot when s21mfc=5; the block is started and tested
 * about 25 s later. One client at a time.
 *
 * open(): ENXIO until the block has passed its test, or for good when it failed; EBUSY while another client has it; EPERM
 * for anybody but mediaserverd and root. On any of them the video is decoded in software.
 *
 * S21_MFC_OPEN gives the parameter sets (Annex B); S21_MFC_DECODE one access unit and the planes of an NV12 picture, which gets the
 * picture that this same access unit decodes to: pictures come in decoding order and none is held back. The kernel copies
 * it there.
 *
 * The patch carries this file's text; tools/test_mfc.py checks that both are the same.
 */
#ifndef S21_MFC_DEV_H
#define S21_MFC_DEV_H

#include <stdint.h>
#include <sys/ioccom.h>

#define S21_MFC_DEV             "/dev/s21-mfc"
#define S21_MFC_ABI             0x21000001u
#define S21_MFC_H264            0u
#define S21_MFC_HEVC            1u
#define S21_MFC_HEADER_MAX      4096u

struct s21_mfc_open {
	uint32_t abi;                   /* in: S21_MFC_ABI */
	uint32_t codec;                 /* in */
	uint64_t header;                /* in: the parameter sets, Annex B */
	uint32_t header_bytes;          /* in: at most S21_MFC_HEADER_MAX */
	uint32_t verdict;               /* out: not 0: the stream is software's, there is no session and the rest is not filled */
	uint32_t width, height;         /* out: the picture shown */
	uint32_t stream_room;           /* out: the most bytes one access unit may be */
	uint32_t pictures;              /* out: the pictures there is room for, for the log */
};

/* verdicts: enum mfc_verdict of hakios.mfc_stream.h, and: */
#define S21_MFC_LEAVE_CODEC     100u    /* this codec's test video was not decoded right at boot */

struct s21_mfc_decode {
	uint64_t stream;                /* in: one access unit, Annex B */
	uint64_t y, uv;                 /* in: where the picture goes */
	uint32_t y_stride, uv_stride;   /* in: bytes a row */
	uint32_t bytes;                 /* in: over stream_room marks an access unit that is not whole: EFBIG */
	uint32_t tag;                   /* in: comes back with its picture */
	uint32_t flags;                 /* in: S21_MFC_SYNC */
	uint32_t shown;                 /* out: a picture came: 0 none */
	uint32_t shown_tag;             /* out */
	uint32_t shown_damaged;         /* out: it leans on a broken one and was not copied: to be dropped */
	uint32_t error_code;            /* out: the firmware's, for the log */
	uint32_t reserved;
};
#define S21_MFC_SYNC            1u      /* H.264 an IDR picture; HEVC an IDR, BLA or CRA picture */

/*
 * S21_MFC_OPEN's errors: EINVAL (arguments, or a header that cannot be read), EBADMSG, ENOMEM (the firmware does not take the stream, or
 * wants more memory than there is), EIO (the block is dead until the next boot).
 *
 * S21_MFC_DECODE's errors: EBADMSG, EFBIG (this access unit is not decoded; the session goes on, and the pictures up to the next
 * sync frame come back damaged). After any other the session is over: ENXIO (none), ESTALE (the stream changed size), EFAULT, EIO.
 */
#define S21_MFC_OPEN            _IOWR('M', 0x30, struct s21_mfc_open)
#define S21_MFC_DECODE          _IOWR('M', 0x31, struct s21_mfc_decode)

#endif /* S21_MFC_DEV_H */
