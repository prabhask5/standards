package main

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"log/slog"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

// What the lines of line.go are on the disk. A machine works for hours, and this program is replaced several times a
// day: the next one goes on where this one was. Of each there is `<id>.json`, what its commands printed in
// `<id>-said-<n>`, and the files and pictures that came from it, all of them named after it.

const (
	keptAfter    = time.Hour // a machine that ended can still be asked what became of it
	leftFor      = 7 * 24 * time.Hour
	keptInAll    = 2 << 30 // of files and pictures, all machines together: the oldest go first
	keptOfOne    = 512 << 20
	saidLater    = 64 << 10
	picturesKept = 60 // of a machine
	largestShot  = 8 << 20
	savedEvery   = time.Second
)

// Kept is what a command left: files, packed, or why there are none.
type Kept struct {
	Of    int       `json:"of"` // the command's number
	Paths []string  `json:"paths"`
	Files int       `json:"files"`
	Size  int64     `json:"size"`
	At    time.Time `json:"at"`
	Says  string    `json:"says,omitempty"`
	Name  string    `json:"-"`
}

// MachineShot is a picture that was among the files somebody fetched.
type MachineShot struct {
	Path string    `json:"path"` // on the machine
	Src  string    `json:"src"`  // where it is
	At   time.Time `json:"at"`
	Name string    `json:"-"`
	Size int64     `json:"-"`
}

var (
	lineID    = regexp.MustCompile(`^[A-Za-z0-9_-]{16,64}$`) // it names files
	portAsked = regexp.MustCompile(`^port \d+( of .+)?$`)    // a request `standards machine open` passed on
	shots     = map[string]string{".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
)

func (x *work) passes() bool { return x.Do == "run" && portAsked.MatchString(x.Name) }

// savedLine is a line as its file has it.
type savedLine struct {
	Secret, Key, Repo, System, Run, Branch string
	Away, VM                               string
	Asleep                                 bool
	Counted, Rests                         time.Time
	Attempt                                int
	Own, Mine                              bool
	Wants                                  *Wants
	Hold                                   time.Duration
	Moved                                  int
	Stands                                 Stands
	Ready, Last, Began, Ended              time.Time
	Files                                  map[string]string
	Kept                                   []savedFile
	Pictures                               []savedShot
	All                                    []savedWork
}
type savedFile struct {
	Kept
	File string
}
type savedShot struct {
	MachineShot
	File  string
	Bytes int64
}
type savedWork struct {
	Work
	Taken       bool
	Stopped     bool
	Left, Ended time.Time
	Came        *Came
}

// remembered reads what the program before this one knew.
func remembered(dir string) (*Lines, error) {
	ls := &Lines{dir: dir, all: map[string]*line{}}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return nil, err
	}
	all, err := filepath.Glob(filepath.Join(dir, "*.json"))
	for _, f := range all {
		id := strings.TrimSuffix(filepath.Base(f), ".json")
		if l := ls.read(id); l != nil {
			ls.all[id] = l
		}
	}
	// What belongs to none of them was on its way when a version before this one ended. (What is new may be of a machine
	// that this moment begins at that one.)
	left, _ := os.ReadDir(dir)
	for _, f := range left {
		id, _, _ := strings.Cut(f.Name(), ".")
		for ls.all[id] == nil && strings.Contains(id, "-") {
			id = id[:strings.LastIndex(id, "-")]
		}
		if info, err := f.Info(); err == nil && (ls.all[id] == nil || strings.HasSuffix(f.Name(), ".new")) && time.Since(info.ModTime()) > time.Hour {
			_ = os.Remove(ls.at(f.Name()))
		}
	}
	return ls, err
}

func (ls *Lines) at(name string) string { return filepath.Join(ls.dir, name) }

func (ls *Lines) read(id string) *line {
	if !lineID.MatchString(id) {
		return nil
	}
	info, err := os.Stat(ls.at(id + ".json"))
	if err != nil {
		return nil
	}
	var v savedLine
	data, err := os.ReadFile(ls.at(id + ".json"))
	if err = errors.Join(err, json.Unmarshal(data, &v)); err != nil {
		slog.Warn("a machine that was here is not known any more", "error", err)
		return nil
	}
	l := &line{id: id, secret: v.Secret, key: v.Key, repo: v.Repo, system: v.System, run: v.Run, branch: v.Branch, attempt: v.Attempt, own: v.Own, mine: v.Mine, wants: v.Wants, hold: v.Hold, moved: v.Moved, stands: v.Stands,
		ready: v.Ready, last: v.Last, began: v.Began, ended: v.Ended, files: map[string]string{}, changed: make(chan struct{}), from: info.ModTime(), away: v.Away, vm: v.VM, asleep: v.Asleep, counted: v.Counted, rests: v.Rests}
	for side, name := range v.Files {
		l.files[side] = ls.at(name)
	}
	for _, x := range v.Kept {
		x.Kept.Name = x.File
		l.kept = append(l.kept, x.Kept)
	}
	for _, x := range v.Pictures {
		x.MachineShot.Name, x.MachineShot.Size = x.File, x.Bytes
		l.pictures = append(l.pictures, x.MachineShot)
	}
	for _, s := range v.All {
		x := &work{Work: s.Work, taken: s.Taken, stopped: s.Stopped, left: s.Left, asked: time.Now(), ended: s.Ended, came: s.Came, gap: s.Came == nil}
		if said, err := os.ReadFile(ls.at(saidName(id, x.N))); err == nil && len(said) >= 8 {
			x.from, x.output = int(binary.BigEndian.Uint64(said)), said[8:]
		}
		l.all = append(l.all, x)
	}
	return l
}

// get is one by its id. For some seconds a new version of this program and the one before may both answer, so what the
// disk has counts where the other one wrote it.
func (ls *Lines) get(id string) *line {
	if !lineID.MatchString(id) {
		return nil
	}
	l := ls.all[id]
	if info, err := os.Stat(ls.at(id + ".json")); err == nil && (l == nil || !info.ModTime().Equal(l.from)) {
		if newer := ls.read(id); newer != nil {
			if l == nil {
				l = newer
				ls.all[id] = l
			} else {
				l.becomes(newer)
			}
		}
	}
	if l != nil {
		l.told = ls.say
	}
	return l
}

// becomes has a line know what another has of it. It stays the same one, and so do its commands: somebody may wait.
func (l *line) becomes(newer *line) {
	all, changed, acts, looked := l.all, l.changed, l.acts, l.looked
	for i, x := range newer.all {
		if i < len(all) {
			*all[i] = *x
		} else {
			all = append(all, x)
		}
	}
	*l = *newer
	l.all, l.changed, l.acts, l.looked = all, changed, acts, looked
	l.tell()
}

func saidName(id string, n int) string { return id + "-said-" + itoa(int64(n)) }

// remember writes a line down at once where it matters, else within a second.
func (ls *Lines) remember(l *line) {
	l.unsaved = true
	if l.matters {
		ls.write(l)
	}
}

func (ls *Lines) write(l *line) {
	v := savedLine{Secret: l.secret, Key: l.key, Repo: l.repo, System: l.system, Run: l.run, Branch: l.branch, Attempt: l.attempt, Own: l.own, Mine: l.mine, Wants: l.wants, Hold: l.hold, Moved: l.moved, Stands: l.stands,
		Ready: l.ready, Last: l.last, Began: l.began, Ended: l.ended, Files: map[string]string{}, Away: l.away, VM: l.vm, Asleep: l.asleep, Counted: l.counted, Rests: l.rests}
	for side, f := range l.files {
		v.Files[side] = filepath.Base(f)
	}
	for _, x := range l.kept {
		v.Kept = append(v.Kept, savedFile{x, x.Name})
	}
	for _, x := range l.pictures {
		v.Pictures = append(v.Pictures, savedShot{x, x.Name, x.Size})
	}
	for _, x := range l.all {
		v.All = append(v.All, savedWork{x.Work, x.taken, x.stopped, x.left, x.ended, x.came})
	}
	before := time.Time{}
	if info, err := os.Stat(ls.at(l.id + ".json")); err == nil {
		before = info.ModTime()
	}
	data, err := json.Marshal(v)
	if err == nil {
		err = whole(ls.at(l.id+".json"), data)
	}
	if info, err := os.Stat(ls.at(l.id + ".json")); err == nil {
		l.from = info.ModTime()
		// (The clock of a file moves every few milliseconds: another who writes it within one tick would not be noticed.)
		if !l.from.After(before) {
			l.from = before.Add(time.Microsecond)
			_ = os.Chtimes(ls.at(l.id+".json"), l.from, l.from)
		}
	}
	if err != nil {
		slog.Error("a machine is not written down: it ends when this program does", "error", err)
	}
	l.unsaved, l.matters = false, false
}

// whole puts a file there in one go: what is read is the one before or this one.
func whole(at string, data []byte) error {
	if err := os.WriteFile(at+".new", data, 0o600); err != nil {
		return err
	}
	// By its time another version of this program sees that a file is another (get), and the system's clock for files
	// stands still for some milliseconds: two that were written in one of those would be the same one.
	if had, err := os.Stat(at); err == nil {
		if now, err := os.Stat(at + ".new"); err == nil && !now.ModTime().After(had.ModTime()) {
			later := had.ModTime().Add(time.Microsecond)
			_ = os.Chtimes(at+".new", later, later)
		}
	}
	return os.Rename(at+".new", at)
}

// outputs writes down what changed since the last time.
func (ls *Lines) outputs() {
	ls.mu.Lock()
	defer ls.mu.Unlock()
	for _, l := range ls.all {
		if !l.unsaved {
			continue
		}
		for _, x := range l.all {
			if !x.unsaid {
				continue
			}
			x.unsaid = false
			if len(x.output) == 0 {
				_ = os.Remove(ls.at(saidName(l.id, x.N)))
				continue
			}
			if err := whole(ls.at(saidName(l.id, x.N)), append(binary.BigEndian.AppendUint64(nil, uint64(x.from)), x.output...)); err != nil {
				slog.Error("what a command printed is not written down", "error", err)
			}
		}
		ls.write(l)
	}
}

func (ls *Lines) tend(ctx context.Context) {
	for {
		select {
		case <-ctx.Done():
			return
		case <-time.After(savedEvery):
			ls.outputs()
		}
	}
}

func (ls *Lines) going() (n int) {
	for _, l := range ls.all {
		if l.ended.IsZero() && l.stands.State != "queued" && !l.mine {
			n++
		}
	}
	return n
}

// leaves says whether there is something of it to look at once it has ended.
func (l *line) leaves() bool { return l.own || l.mine || len(l.kept) > 0 || len(l.pictures) > 0 }

func (l *line) keptFor() time.Duration {
	if l.leaves() {
		return leftFor
	}
	return keptAfter
}

// forget takes away all there is of one.
func (ls *Lines) forget(l *line) {
	all, _ := filepath.Glob(ls.at(l.id + "-*"))
	for _, f := range append(all, ls.at(l.id+".json")) {
		_ = os.Remove(f)
	}
}

// scanned is what a file that came from a machine has in it.
type scanned struct {
	files    int
	pictures []MachineShot
}

// looks reads through a file that is on its way, and puts aside the pictures in it. What is no packed file has none.
func (ls *Lines) looks(id, file string) (out scanned) {
	f, err := os.Open(file)
	if err != nil {
		return out
	}
	defer f.Close()
	z, err := gzip.NewReader(f)
	if err != nil {
		return out
	}
	for t := tar.NewReader(io.LimitReader(z, 4<<30)); ; { // (a small file can unpack to very much)
		h, err := t.Next()
		if err != nil {
			return out
		}
		if h.Typeflag != tar.TypeReg {
			continue
		}
		out.files++
		kind := strings.ToLower(path.Ext(h.Name))
		if shots[kind] == "" || h.Size > largestShot || h.Size == 0 || len(out.pictures) == picturesKept {
			continue
		}
		to, err := os.CreateTemp(ls.dir, id+"-shot-*"+kind)
		if err != nil {
			return out
		}
		n, err := io.Copy(to, t)
		if err = errors.Join(err, to.Close()); err != nil {
			_ = os.Remove(to.Name())
			return out
		}
		out.pictures = append(out.pictures, MachineShot{Path: path.Clean(h.Name), At: time.Now().UTC(), Name: filepath.Base(to.Name()), Size: n})
	}
}

// shows adds pictures. One that was fetched before is the newer one from then on.
func (ls *Lines) shows(l *line, all []MachineShot) {
	for _, p := range all {
		l.pictures = slices.DeleteFunc(l.pictures, func(had MachineShot) bool {
			if had.Path == p.Path {
				_ = os.Remove(ls.at(had.Name))
			}
			return had.Path == p.Path
		})
		l.pictures = append(l.pictures, p)
	}
	for len(l.pictures) > picturesKept {
		_ = os.Remove(ls.at(l.pictures[0].Name))
		l.pictures = l.pictures[1:]
	}
	ls.fits(l)
}

// keep has what a command left stay here. The same files sent again, because the answer was lost, take their own place.
func (ls *Lines) keep(l *line, x *work, file string, files int) {
	size := int64(0)
	if info, err := os.Stat(file); err == nil {
		size = info.Size()
	}
	ls.unkeep(l, x)
	l.kept = append(l.kept, Kept{Of: x.For, Paths: x.Paths, Files: files, Size: size, At: time.Now().UTC(), Name: filepath.Base(file)})
	ls.fits(l)
}

func (ls *Lines) unkeep(l *line, x *work) {
	l.kept = slices.DeleteFunc(l.kept, func(k Kept) bool {
		if k.Of == x.For && k.Name != "" {
			_ = os.Remove(ls.at(k.Name))
		}
		return k.Of == x.For
	})
}

// kept is how the packing ended: what is not here, and why.
func (ls *Lines) kept(l *line, x *work, came Came) {
	at := slices.IndexFunc(l.kept, func(k Kept) bool { return k.Of == x.For })
	if at < 0 {
		l.kept, at = append(l.kept, Kept{Of: x.For, Paths: x.Paths, At: time.Now().UTC()}), len(l.kept)
	}
	l.kept[at].Says = strings.TrimSpace(came.Says)
	if l.kept[at].Name == "" && l.kept[at].Says == "" {
		l.kept[at].Says = "there was nothing to keep"
	}
}

// size is what there is of a machine on the disk, without what is on its way.
func (l *line) size() (n int64) {
	for _, x := range l.kept {
		n += x.Size
	}
	for _, x := range l.pictures {
		n += x.Size
	}
	for _, x := range l.all {
		n += int64(len(x.output))
	}
	return n
}

// fits lets files go where there are too many: of one machine its oldest, and of all of them those of the machines that
// ended longest ago.
func (ls *Lines) fits(l *line) {
	for i := range l.kept {
		if l.size() <= keptOfOne || i == len(l.kept)-1 {
			break
		}
		if k := &l.kept[i]; k.Name != "" {
			_ = os.Remove(ls.at(k.Name))
			k.Name, k.Size, k.Says = "", 0, "newer files took its place"
		}
	}
	sum, old := int64(0), []*line{}
	for _, x := range ls.all {
		n := x.size()
		if sum += n; x != l && !x.ended.IsZero() && x.vm == "" && n > 0 {
			old = append(old, x)
		}
	}
	slices.SortFunc(old, func(a, b *line) int { return a.ended.Compare(b.ended) })
	for _, x := range old {
		if sum <= keptInAll {
			return
		}
		sum -= x.size()
		delete(ls.all, x.id)
		ls.forget(x)
	}
}

// shortened keeps the end of what each command of a machine printed, once it has ended a while ago.
func (l *line) shortened() {
	for _, x := range l.all {
		if more := len(x.output) - saidLater; more > 0 {
			x.output, x.from, x.unsaid, l.unsaved = append([]byte{}, x.output[more:]...), x.from+more, true, true
		}
	}
}

// open is a file of a machine, which only this program names.
func (ls *Lines) open(name string) (*os.File, error) {
	if name == "" || name != filepath.Base(name) {
		return nil, fs.ErrNotExist
	}
	return os.Open(ls.at(name))
}
