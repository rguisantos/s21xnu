/* Public network probe for a manually invoked, owned diagnostic executable.
 * No new services, entitlements, account data, trust callbacks or persistent
 * session state. No response bodies, URLs or addresses in the report. */
#import <Foundation/Foundation.h>
#import <SystemConfiguration/SystemConfiguration.h>
#include <netdb.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <stdio.h>
#include <dispatch/dispatch.h>

typedef struct { int rc, v4, v6; } DNSResult;
typedef struct { long http, error, bytes, catalog; } HTTPResult;
typedef struct { const char *label, *host, *url; BOOL search; } Target;
static const Target targets[] = {
    {"control", "www.example.com", "https://www.example.com/", NO},
    {"store", "apps.apple.com", "https://apps.apple.com/br/app/id650377962", NO},
    {"search", "itunes.apple.com", "https://itunes.apple.com/search?term=vlc&country=br&media=software&entity=software&limit=1", YES},
};
enum { DNS_TIMEOUT = -10000, HTTP_TIMEOUT = -10000, HTTP_TOO_LARGE = -10001 };
static const NSUInteger body_limit = 64 * 1024;

static DNSResult resolve(const char *host)
{
    __block DNSResult result = {DNS_TIMEOUT, 0, 0};
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        struct addrinfo hints = {.ai_family = AF_UNSPEC, .ai_socktype = SOCK_STREAM}, *list = NULL;
        DNSResult r = {.rc = getaddrinfo(host, "443", &hints, &list)};
        if (r.rc == 0) {
            for (struct addrinfo *a = list; a; a = a->ai_next) {
                if (a->ai_family == AF_INET) r.v4++;
                if (a->ai_family == AF_INET6) r.v6++;
            }
        }
        if (list) freeaddrinfo(list);
        result = r;
        dispatch_semaphore_signal(done);
    });
    if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 8 * NSEC_PER_SEC)))
        return (DNSResult){DNS_TIMEOUT, 0, 0};
    return result;
}

static long reachability(void)
{
    __block long result = -1;
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        struct sockaddr_in addr = {.sin_len = sizeof(addr), .sin_family = AF_INET};
        SCNetworkReachabilityRef ref = SCNetworkReachabilityCreateWithAddress(NULL, (const struct sockaddr *)&addr);
        SCNetworkReachabilityFlags flags = 0;
        if (ref) {
            if (SCNetworkReachabilityGetFlags(ref, &flags)) result = (long)flags;
            CFRelease(ref);
        }
        dispatch_semaphore_signal(done);
    });
    if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC))) return -1;
    return result;
}

@interface StoreProbeDelegate : NSObject <NSURLSessionDataDelegate>
@property(nonatomic) HTTPResult result;
@property(nonatomic) BOOL search;
@property(nonatomic, strong) NSMutableData *body;
@property(nonatomic, strong) dispatch_semaphore_t done;
@end
@implementation StoreProbeDelegate
- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task
 didReceiveResponse:(NSURLResponse *)response completionHandler:(void (^)(NSURLSessionResponseDisposition))completion
{
    HTTPResult r = self.result;
    if ([response isKindOfClass:NSHTTPURLResponse.class])
        r.http = ((NSHTTPURLResponse *)response).statusCode;
    self.result = r;
    completion(NSURLSessionResponseAllow);
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
 willPerformHTTPRedirection:(NSHTTPURLResponse *)response newRequest:(NSURLRequest *)request
 completionHandler:(void (^)(NSURLRequest *))completion
{
    // Record the initial HTTP status. Do not follow to another origin.
    HTTPResult r = self.result; r.http = response.statusCode; self.result = r;
    completion(nil);
}
- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task didReceiveData:(NSData *)data
{
    if (data.length > body_limit - self.body.length) {
        HTTPResult r = self.result; r.error = HTTP_TOO_LARGE; self.result = r;
        [task cancel];
        return;
    }
    [self.body appendData:data];
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task didCompleteWithError:(NSError *)error
{
    HTTPResult r = self.result;
    if (error && r.error == 0) {
        r.error = [error.domain isEqualToString:NSURLErrorDomain] ? error.code : -10002;
    }
    r.bytes = (long)self.body.length;
    if (self.search && !r.error && r.http >= 200 && r.http < 300) {
        id json = [NSJSONSerialization JSONObjectWithData:self.body options:0 error:NULL];
        if ([json isKindOfClass:NSDictionary.class]) {
            id results = json[@"results"];
            if ([results isKindOfClass:NSArray.class]) r.catalog = (long)[results count];
        }
    }
    self.result = r;
    dispatch_semaphore_signal(self.done);
}
@end

static HTTPResult https(Target target)
{
    StoreProbeDelegate *delegate = [StoreProbeDelegate new];
    delegate.result = (HTTPResult){0, 0, 0, -1};
    delegate.done = dispatch_semaphore_create(0);
    delegate.body = [NSMutableData data];
    delegate.search = target.search;
    NSURLSessionConfiguration *cfg = NSURLSessionConfiguration.ephemeralSessionConfiguration;
    cfg.HTTPCookieStorage = nil;
    cfg.HTTPShouldSetCookies = NO;
    cfg.URLCredentialStorage = nil;
    cfg.URLCache = nil;
    cfg.requestCachePolicy = NSURLRequestReloadIgnoringLocalCacheData;
    cfg.timeoutIntervalForRequest = 10;
    cfg.timeoutIntervalForResource = 12;
    NSOperationQueue *queue = [NSOperationQueue new];
    queue.maxConcurrentOperationCount = 1;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:cfg delegate:delegate delegateQueue:queue];
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:
                                    [NSURL URLWithString:[NSString stringWithUTF8String:target.url]]];
    request.HTTPMethod = target.search ? @"GET" : @"HEAD";
    NSURLSessionDataTask *task = [session dataTaskWithRequest:request];
    [task resume];
    if (dispatch_semaphore_wait(delegate.done, dispatch_time(DISPATCH_TIME_NOW, 15 * NSEC_PER_SEC))) {
        [session invalidateAndCancel];
        return (HTTPResult){0, HTTP_TIMEOUT, 0, -1};
    }
    HTTPResult r = delegate.result;
    [session finishTasksAndInvalidate];
    return r;
}

int main(void)
{
    @autoreleasepool {
        puts("S21NET1 start");
        fflush(stdout);
        for (unsigned i = 0; i < sizeof(targets)/sizeof(targets[0]); i++) {
            Target t = targets[i];
            DNSResult d = resolve(t.host);
            /* Reachability uses an address-independent snapshot of the default
             * route, so it cannot block on another named DNS request. Basic
             * route flags are collected in the helper below. */
            long reach = reachability();
            printf("S21NET1 target=%s dns=%d v4=%d v6=%d reach=%ld\n",
                   t.label, d.rc, d.v4, d.v6, reach);
            fflush(stdout);
            HTTPResult h = https(t);
            printf("S21NET1 target=%s http=%ld net=%ld bytes=%ld catalog=%ld\n",
                   t.label, h.http, h.error, h.bytes, h.catalog);
            fflush(stdout);
        }
        puts("S21NET1 end");
    }
    return 0;
}
