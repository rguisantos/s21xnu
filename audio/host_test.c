/* SweetAudio.c on a Mac, called as the audio server calls it: the factory, the four devices under their names, and a clock that runs.
 * What it writes for the speaker goes into a pipe here, to be looked at as the kernel would. */
#include "SweetAudio.c"
#include <assert.h>

static UInt32
get(AudioServerPlugInDriverRef r, AudioObjectID o, UInt32 selector, UInt32 scope, void *to, UInt32 room)
{
	AudioObjectPropertyAddress a = { selector, scope, 0 };
	UInt32 size = 0, n = 0;

	assert((*r)->HasProperty(r, o, 0, &a));
	assert((*r)->GetPropertyDataSize(r, o, 0, &a, 0, NULL, &size) == 0 && size <= room);
	assert((*r)->GetPropertyData(r, o, 0, &a, 0, NULL, room, &n, to) == 0 && n == size);
	return n;
}

int
main(void)
{
	AudioServerPlugInDriverRef r = SweetAudio_Create(NULL, kAudioServerPlugInTypeUUID);
	const char *const names[] = { "Speaker", "Hawking", "Actuator", "Codec" };
	AudioObjectID dev[8];
	void *same = NULL;

	assert(r != NULL && SweetAudio_Create(NULL, IUnknownUUID) == NULL);
	assert((*r)->QueryInterface(r, CFUUIDGetUUIDBytes(kAudioServerPlugInDriverInterfaceUUID), &same) == S_OK && same == r);
	assert((*r)->Initialize(r, NULL) == 0);
	assert(get(r, 1, kAudioPlugInPropertyDeviceList, kAudioObjectPropertyScopeGlobal, dev, sizeof(dev)) == 16);
	for (int i = 0; i < 4; i++) {
		CFStringRef uid = NULL;
		char s[32];

		get(r, dev[i], kAudioDevicePropertyDeviceUID, kAudioObjectPropertyScopeGlobal, &uid, sizeof(uid));
		assert(CFStringGetCString(uid, s, sizeof(s), kCFStringEncodingUTF8) && strcmp(s, names[i]) == 0);
		CFRelease(uid);
	}
	printf("ok the four devices, by the names iOS looks for\n");

	Float64 at = -1, then;
	UInt64 host_at, host_then, seed;
	static int16_t sound[1024];
	AudioServerPlugInIOCycleInfo cycle = { 0 };

	assert((*r)->StartIO(r, dev[0], 1) == 0);
	assert((*r)->GetZeroTimeStamp(r, dev[0], 1, &then, &host_then, &seed) == 0 && then == 0);
	sound[7] = 9000;
	assert((*r)->DoIOOperation(r, dev[0], OBJECT_SPEAKER_OUTPUT, 1, kAudioServerPlugInIOOperationWriteMix, 512, &cycle, sound, NULL) == 0);
	usleep(1100000);        /* three periods of 16384 frames at 48 kHz are 1.024 s */
	assert((*r)->GetZeroTimeStamp(r, dev[0], 1, &at, &host_at, &seed) == 0 && at >= 3 * 16384.0 && at < 30 * 16384.0);
	double rate = (at - then) * 1e9;
	mach_timebase_info_data_t tb;
	mach_timebase_info(&tb);
	rate /= (double)(host_at - host_then) * tb.numer / tb.denom;
	assert(rate > 47999 && rate < 48001);
	assert((*r)->StopIO(r, dev[0], 1) == 0);
	printf("ok its clock runs at %.1f frames a second, and sound given to it is dropped\n", rate);

	/* the same with the kernel's node there: the head, the samples, the time and the volume */
	int p[2];
	struct { struct sound_head h; int16_t s[1024]; } got;
	Float32 half = 0.5f;
	AudioObjectPropertyAddress v = { kAudioLevelControlPropertyScalarValue, kAudioObjectPropertyScopeGlobal, 0 };
	UInt32 latency = 0;

	assert(sizeof(struct sound_head) == 24 && pipe(p) == 0);
	atomic_store(&sound_fd, p[1]);
	assert((*r)->SetPropertyData(r, OBJECT_SPEAKER_VOLUME, 0, &v, 0, NULL, sizeof(half), &half) == 0);
	assert((*r)->StartIO(r, dev[0], 1) == 0);
	cycle.mOutputTime.mFlags = kAudioTimeStampSampleTimeValid;
	for (int i = 0; i < 3; i++) {
		cycle.mOutputTime.mSampleTime = 1000 + 512 * i;
		assert((*r)->DoIOOperation(r, dev[0], OBJECT_SPEAKER_OUTPUT, 1, kAudioServerPlugInIOOperationWriteMix, 512, &cycle, sound, NULL) == 0);
		assert(read(p[0], &got, sizeof(got)) == (ssize_t)sizeof(got));
		assert(got.h.magic == SOUND_MAGIC && got.h.frames == 512 && got.s[7] == 9000 && got.h.zero == 0);
		assert(got.h.gain > 4100 && got.h.gain < 4180);          /* half way up: 24 dB down */
		assert(got.h.due == devices[0].anchor + (UInt64)((1000 + 512 * i) * ticks_per_frame));
	}
	cycle.mOutputTime.mFlags = 0;                                   /* a HAL that gives no time: they follow */
	assert((*r)->DoIOOperation(r, dev[0], OBJECT_SPEAKER_OUTPUT, 1, kAudioServerPlugInIOOperationWriteMix, 512, &cycle, sound, NULL) == 0);
	assert(read(p[0], &got, sizeof(got)) == (ssize_t)sizeof(got));
	assert(got.h.due == devices[0].anchor + (UInt64)((1000 + 512 * 3) * ticks_per_frame));
	assert((*r)->StopIO(r, dev[0], 1) == 0);
	get(r, dev[0], kAudioDevicePropertyLatency, kAudioObjectPropertyScopeOutput, &latency, sizeof(latency));
	assert(latency == SOUND_LATENCY);
	printf("ok with the kernel's speaker, sound goes there with its time and volume\n");
	return 0;
}
