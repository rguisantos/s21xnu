/* SweetAudio.c on a Mac, called as the audio server calls it: the factory, the four devices under their names, and a clock that runs. */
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
	return 0;
}
