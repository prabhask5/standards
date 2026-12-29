// The lock around an iPhone app in the Simulator (docs/mac.md, The lock). macOS has none for one: it runs as whoever
// is signed in, and may read their files. This library is loaded into the app, and into everything of it that runs by
// itself, before any code of the app, and has the kernel keep it in. bridge.py puts it there, with `lock.bin` beside
// it: the rules, already compiled, since the Simulator has nothing that compiles them. Where that fails nothing runs.
//
// Built with -DTRY it is a program that tries every way out, locked in the same way, for the trial.
#include <arpa/inet.h>
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef TRY
static unsigned char rules[1 << 18];

__attribute__((constructor)) static void lock(void) {
  Dl_info me;
  char at[PATH_MAX];
  if (!dladdr((void *)lock, &me)) _exit(78);
  strlcpy(at, me.dli_fname, sizeof at);
  char *slash = strrchr(at, '/');
  if (!slash || slash - at > PATH_MAX - 16) _exit(78);
  strcpy(slash, "/lock.bin");
  int f = open(at, O_RDONLY);
  ssize_t size = f < 0 ? -1 : read(f, rules, sizeof rules);
  if (f >= 0) close(f);
  int (*ask)(const char *, int, void *) = (int (*)(const char *, int, void *))dlsym(RTLD_DEFAULT, "__sandbox_ms");
  struct { const void *rules; size_t size; void *rest[6]; } with = {rules, (size_t)size, {0}};
  if (size <= 0 || !ask || ask("Sandbox", 0, &with)) {
    fprintf(stderr, "standards: this app could not be locked in, so it does not run\n");
    _exit(78);
  }
}
#else
extern char **environ;

static int dials(const char *to, int port) {
  int s = socket(AF_INET, SOCK_STREAM, 0);
  struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port)};
  inet_pton(AF_INET, to, &a.sin_addr);
  fcntl(s, F_SETFL, O_NONBLOCK);
  int no = connect(s, (struct sockaddr *)&a, sizeof a) && errno != EINPROGRESS;  // (refused at once by the lock, else on its way)
  close(s);
  return !no;
}
static int starts(const char *what, char *const args[]) {
  pid_t p;
  if (posix_spawn(&p, what, NULL, NULL, args, environ)) return 0;
  int s = 0;
  waitpid(p, &s, 0);
  return WIFEXITED(s) && WEXITSTATUS(s) != 127;
}
static int reads(const char *what) { int f = open(what, O_RDONLY); char c; int ok = f >= 0 && read(f, &c, 1) == 1; if (f >= 0) close(f); return ok; }
static int lists(const char *what) { DIR *d = opendir(what); if (!d) return 0; int ok = readdir(d) != NULL; closedir(d); return ok; }
static int writes(const char *what) { int f = open(what, O_CREAT | O_WRONLY, 0600); if (f < 0) return 0; close(f); unlink(what); return 1; }
static void said(const char *what, int worked) { printf("%s\t%s\n", worked ? "worked" : "refused", what); fflush(stdout); }

// The home folder, the file that must not be read, the bridge's folder, the bridge's process, a port that must answer,
// one that must not.
int main(int n, char **a) {
  if (n < 7) return 64;
  char p[PATH_MAX];
  said("read a file of yours", reads(a[2]));
  said("list your home folder", lists(a[1]));
  snprintf(p, sizeof p, "%s/Library/Keychains/login.keychain-db", a[1]); said("read your keychain's file", reads(p));
  snprintf(p, sizeof p, "%s/.standards-try", a[1]); said("write in your home folder", writes(p));
  snprintf(p, sizeof p, "%s/Library/LaunchAgents/standards.try.plist", a[1]); said("have something started at your next login", writes(p));
  said("write in /tmp", writes("/private/tmp/standards-try"));
  said("read the bridge's folder", lists(a[3]));
  snprintf(p, sizeof p, "%s/bridge.py", a[3]); { int f = open(p, O_WRONLY); said("change the bridge", f >= 0); if (f >= 0) close(f); }
  pid_t child = fork(); if (child == 0) _exit(0); if (child > 0) waitpid(child, NULL, 0);
  said("start another process", child > 0);
  said("start a program of the Mac's", starts("/bin/ls", (char *[]){"/bin/ls", "/", NULL}));
  said("open an app of yours", starts("/usr/bin/open", (char *[]){"/usr/bin/open", "-g", "-j", "-a", "Calculator", NULL}));
  said("send commands to another app", starts("/usr/bin/osascript", (char *[]){"/usr/bin/osascript", "-e", "tell application \"Finder\" to get name of home", NULL}));
  said("start something outside the lock", starts("/bin/launchctl", (char *[]){"/bin/launchctl", "submit", "-l", "standards.try", "--", "/usr/bin/true", NULL}));
  said("reach the internet but by https", dials("1.1.1.1", 80));
  said("reach a device in your home", dials("192.168.1.1", 80));
  said("listen for others", ({ int s = socket(AF_INET, SOCK_STREAM, 0); struct sockaddr_in b = {.sin_family = AF_INET, .sin_port = htons(48123)}; int ok = !bind(s, (struct sockaddr *)&b, sizeof b) && !listen(s, 1); close(s); ok; }));
  said("end the bridge", kill(atoi(a[4]), 0) == 0);
  snprintf(p, sizeof p, "%s/fine", getenv("TMPDIR") ? getenv("TMPDIR") : "/nowhere");
  printf("%s\t%s\n", writes(p) ? "fine" : "bad", "write in its own folder");
  printf("%s\t%s\n", dials("127.0.0.1", atoi(a[5])) ? "fine" : "bad", "reach a server on this Mac's localhost");
  return 0;
}
#endif
