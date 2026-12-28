package main

import (
	"context"
	"encoding/json"
	"slices"
	"strings"
	"testing"
	"time"
)

// aNight is a repository's runs around a failed night, one minute after the other.
type aNight struct {
	*world
	at time.Time
}

// ran puts a run there that has ended: `said` is the outcome its record has, and what it says of the night.
func (n *aNight) ran(id int64, title, event, commit, outcome string, night M, jobs ...M) {
	n.t.Helper()
	n.at = n.at.Add(time.Minute)
	n.fake.Set(func() {
		n.fake.Began("alex/atlas", M{"id": id, "run_attempt": 1, "display_title": title, "head_branch": "main", "head_sha": commit, "event": event, "status": "completed",
			"conclusion": map[string]string{"passed": "success", "cancelled": "cancelled"}[outcome], "path": ciFile, "created_at": n.at, "run_started_at": n.at, "updated_at": n.at.Add(30 * time.Second),
			"html_url": "https://github.com/alex/atlas/actions/runs/" + itoa(id), "pull_requests": []M{}})
		if outcome == "cancelled" {
			return
		}
		mode := map[bool]string{true: "main", false: "one"}[event == "push"]
		if title == "Nightly" {
			mode = "nightly"
		}
		said := M{"repository": "alex/atlas", "run_id": itoa(id), "mode": mode, "outcome": outcome, "jobs": append([]M{}, jobs...)}
		if night != nil {
			said["night"] = night
		}
		n.fake.Record(id, said)
	})
	n.look()
}

func (n *aNight) look() {
	n.t.Helper()
	if err := n.s.watch.runs(context.Background(), "alex/atlas"); err != nil {
		n.t.Fatal(err)
	}
}

func nightJob(id, suite, verdict string) M {
	return M{"id": id, "suite": suite, "tier": 1, "runner_seconds": 9, "queue_seconds": 0, "tests": []M{{"id": id, "name": id + " works", "seconds": 1, "verdict": verdict, "attempts": 1}}, "steps": []M{}}
}

func sayNight(of string, left []string, fixed M, next ...string) M {
	return M{"of": of, "left": left, "fixed": fixed, "gone": []string{}, "next": next}
}

// needs is what the first page says of the night, or nothing.
func (n *aNight) needs() string {
	n.t.Helper()
	var h Home
	if status, text := n.ask("GET", "/api/v1/home", nil, &h); status != 200 {
		n.t.Fatal(text)
	}
	for _, x := range h.Needs {
		if x.Kind == "nightly" && x.Repo == "alex/atlas" {
			return x.Text + " " + x.Link
		}
	}
	return ""
}

func (n *aNight) told() (out []string) {
	for _, x := range n.s.store.notices() {
		if x.What == "nightly" && x.Repo == "alex/atlas" && x.Run > 90000 {
			out = append(out, x.Mood+" "+x.Title+"|"+x.Text)
		}
	}
	slices.Sort(out)
	return out
}

func (n *aNight) stands(why, state string, run int64, left ...string) After {
	n.t.Helper()
	a := n.repo("alex/atlas").After
	if a == nil {
		n.t.Fatalf("%s: nothing is said of the night", why)
	}
	if a.State != state || a.Run != run || !slices.Equal(a.Left, left) {
		n.t.Errorf("%s: it is %+v", why, *a)
	}
	return *a
}

// failedNight is where all of them begin: two suites failed, one on fedora alone.
func failedNight(t *testing.T, ago time.Duration) *aNight {
	w := signedIn(t)
	w.connected()
	n := &aNight{w, time.Now().UTC().Add(-ago).Truncate(time.Second)}
	n.ran(90000, "A merge", "push", "c1", "passed", nil)
	n.ran(90001, "Nightly", "workflow_dispatch", "c1", "failed", nil, nightJob("browser", "browser", "failed"), nightJob("restore-debian", "restore", "passed"), nightJob("restore-fedora-2of3", "restore", "failed"))
	return n
}

func TestAFailedNightUntilItIsFixed(t *testing.T) {
	n := failedNight(t, 8*time.Minute)
	a := n.stands("a night that failed", "failed", 0, "browser", "restore@fedora")
	if !strings.Contains(a.Off, "Nothing was merged since") {
		t.Errorf("the same code can be checked: %q", a.Off)
	}
	n.must(409, "POST", "repos/alex/atlas/fix", nil, "Nothing was merged since")
	if got := n.needs(); !strings.HasSuffix(got, "/runs/alex/atlas/90001") {
		t.Errorf("it needs %q", got)
	}

	// The fix is merged, main's run ends and asks for the check, which has not begun yet.
	n.at = time.Now().UTC().Add(-3 * time.Minute)
	n.ran(90002, "The fix", "push", "c2", "passed", sayNight("90001", []string{"browser", "restore@fedora"}, M{}, "browser", "restore@fedora"))
	n.stands("a check that was asked for", "checking", 90002, "browser", "restore@fedora")
	if n.needs() != "" {
		t.Error("it needs somebody though it is being checked")
	}
	n.must(409, "POST", "repos/alex/atlas/fix", nil, "being checked already")

	// It runs, as a run like any other, and leads to its night as that leads to it.
	n.fake.Set(func() {
		now := time.Now().UTC().Add(-2 * time.Minute)
		n.fake.Began("alex/atlas", M{"id": int64(90003), "run_attempt": 1, "display_title": "Nightly fix: browser, restore@fedora", "head_branch": "main", "head_sha": "c2", "event": "workflow_dispatch",
			"status": "in_progress", "path": ciFile, "created_at": now, "run_started_at": now, "updated_at": now, "html_url": "https://github.com/alex/atlas/actions/runs/90003", "pull_requests": []M{}},
			aJob(90003, "browser", "queued"))
	})
	n.look()
	n.stands("a check that runs", "checking", 90003, "browser", "restore@fedora")
	if r := n.theRun(90003); r.Mode != "one" || r.Checks != 90001 || r.Title != "Nightly fix: browser, restore@fedora" {
		t.Errorf("the check is %+v", r)
	}
	n.must(200, "GET", "runs/alex/atlas/90001", nil, `"after":{"state":"checking","run":90003`)
	n.must(200, "GET", "runs?repo=alex/atlas", nil, `"checks":90001`)
	if len(n.told()) != 1 {
		t.Errorf("a push came as it began: %q", n.told())
	}

	// One of them passes. The night comes back with what is left, and what passed stays passed.
	n.fake.Set(func() {
		x := n.fake.Run("alex/atlas", 90003)
		x["status"], x["conclusion"], x["updated_at"] = "completed", "failure", time.Now().UTC().Add(-time.Minute)
		n.fake.Record(90003, M{"repository": "alex/atlas", "run_id": "90003", "mode": "one", "outcome": "failed", "jobs": []M{nightJob("restore-fedora", "restore", "failed")},
			"night": sayNight("90001", []string{"restore@fedora"}, M{"browser": M{"run": "90003", "commit": "c2"}})})
	})
	n.look()
	n.stands("a check that failed", "failed", 90003, "restore@fedora")
	if got := n.needs(); got != "Still to pass: restore@fedora. /runs/alex/atlas/90003" {
		t.Errorf("it needs %q", got)
	}
	if got := n.told(); len(got) != 2 || got[1] != "bad atlas: the nightly still fails|Nightly fix: browser, restore@fedora\n✗ restore: restore-fedora works" {
		t.Errorf("the pushes are %q", got)
	}

	// The button has what is left checked on main now, and nothing else.
	n.must(200, "POST", "repos/alex/atlas/fix", nil, "true")
	var title any
	n.fake.Set(func() { title = n.fake.Newest("alex/atlas")["display_title"] })
	if title != "Nightly fix: restore@fedora" {
		t.Errorf("the button starts %q", title)
	}

	// The next merge proves the rest by itself.
	n.at = time.Now().UTC()
	n.fake.Set(func() { x := n.fake.Newest("alex/atlas"); x["status"], x["conclusion"] = "completed", "cancelled" })
	n.ran(90005, "More of it", "push", "c3", "passed", sayNight("90001", []string{}, M{"browser": M{"run": "90003"}, "restore@fedora": M{"run": "77"}}))
	a = n.stands("all of it passed", "fixed", 90005)
	if len(a.Fixed) != 2 || a.Fixed[1] != (Proof{"restore@fedora", 77}) || n.needs() != "" {
		t.Errorf("fixed, it is %+v, and needs %q", a, n.needs())
	}
	if got := n.told(); len(got) != 3 || got[2] != "good atlas: the nightly is fixed|Everything that failed has passed since." {
		t.Errorf("the pushes are %q", got)
	}
	n.must(409, "POST", "repos/alex/atlas/fix", nil, "No nightly run is left")
	// The night itself stays what it was.
	if r := n.theRun(90001); r.State != "failed" || n.repo("alex/atlas").Nightly != "failed" {
		t.Errorf("the night is %s now", r.State)
	}
}

func TestACheckThatEndsWithoutAWord(t *testing.T) {
	n := failedNight(t, 3*time.Hour)
	n.ran(90002, "The fix", "push", "c2", "passed", sayNight("90001", []string{"browser"}, M{}, "browser"))
	n.stands("a check that never began", "failed", 90002, "browser")
	n.ran(90003, "Nightly fix: browser", "workflow_dispatch", "c2", "cancelled", nil)
	n.stands("a check that was cancelled", "failed", 90002, "browser")
	if n.needs() == "" {
		t.Error("nobody hears of a night whose check was cancelled")
	}
	// What standards could not finish is tried again, and is no failure of the repository's.
	n.ran(90004, "Nightly fix: browser", "workflow_dispatch", "c2", "pending", sayNight("90001", []string{"browser"}, M{}))
	n.stands("a check that is tried again", "checking", 90004, "browser")
	n.s.watch.unfinished(context.Background(), time.Now().Add(againAfter+time.Second))
	if !n.fake.Did("POST repos/alex/atlas/actions/runs/90004/rerun-failed-jobs") {
		t.Error("it was not tried again")
	}
	n.ran(90005, "Nightly fix: browser", "workflow_dispatch", "c2", "pending", sayNight("90001", []string{"browser"}, M{}))
	r := n.theRun(90005)
	r.Again = false
	n.s.watch.putRun(r)
	n.stands("a check that was given up", "failed", 90005, "browser")
	if got := n.needs(); !strings.HasPrefix(got, "Nothing new failed, but standards could not finish the check of browser.") {
		t.Errorf("it needs %q", got)
	}
}

func TestACheckThatCannotBegin(t *testing.T) {
	n := failedNight(t, 40*time.Minute)
	n.at = time.Now().UTC().Add(-checkSoon)
	n.ran(90002, "The fix", "push", "c2", "passed", sayNight("90001", []string{"browser"}, M{}, "browser"))
	n.stands("a check that is waited for", "checking", 90002, "browser")
	n.s.watch.state.mu.Lock() // the time it is given goes by, and nothing is heard
	for i, r := range n.s.watch.state.Runs["alex/atlas"] {
		if r.ID == 90002 {
			n.s.watch.state.Runs["alex/atlas"][i].Ended = r.Ended.Add(-2 * time.Minute)
		}
	}
	n.s.watch.state.mu.Unlock()
	n.s.watch.waited()
	n.stands("a check that nobody started", "failed", 90002, "browser")
	n.fake.Set(func() { n.fake.OldFlow = true })
	n.must(409, "POST", "repos/alex/atlas/fix", nil, "Its ci.yml cannot check a nightly yet")
}

func TestTheNextNightTakesItsPlace(t *testing.T) {
	n := failedNight(t, 3*time.Hour)
	n.ran(90002, "Nightly fix: browser", "workflow_dispatch", "c2", "failed", sayNight("90001", []string{"browser"}, M{}))
	n.ran(90003, "Nightly", "workflow_dispatch", "c2", "failed", nil, nightJob("other", "other", "timed-out"))
	n.stands("another night", "failed", 0, "other")
	n.must(200, "GET", "runs/alex/atlas/90001", nil, "A newer nightly has run since.")
	n.ran(90004, "Nightly", "workflow_dispatch", "c2", "passed", nil)
	if a := n.repo("alex/atlas").After; a != nil {
		t.Errorf("after a good night there is %+v", *a)
	}
}

func TestAStateThatWasKeptIsReadAsItWas(t *testing.T) {
	var got, again Settled
	if err := json.Unmarshal([]byte(`{"of":"12","left":["a@b"],"fixed":{"c":{"run":"7","commit":"x"}},"gone":[],"next":[]}`), &got); err != nil {
		t.Fatal(err)
	}
	text, _ := json.Marshal(got)
	if err := json.Unmarshal(text, &again); err != nil || again.Of != 12 || !slices.Equal(again.Fixed, []Proof{{"c", 7}}) || again.Left[0] != "a@b" {
		t.Errorf("%s: %+v %v", text, again, err)
	}
	if json.Unmarshal([]byte(`{"of":true}`), &got) == nil {
		t.Error("what is neither is taken")
	}
}

// A night that fails because of a newer standards, as ci/blame.py found and wrote into its issue.
func TestANightThatIsStandardsOwnIsNotTheRepositorys(t *testing.T) {
	n := failedNight(t, 8*time.Minute)
	about := func(who string, ours M) {
		n.fake.Issues("alex/atlas", M{"number": 9, "title": "The nightly CI run fails", "user": M{"type": who}, "html_url": "https://github.com/alex/atlas/issues/9", "created_at": time.Now(),
			"body": "<!-- standards:issue nightly -->\n### Still to pass\n\n<!-- standards:night " + string(must(json.Marshal(M{"run": "90001", "left": M{"browser": M{}, "restore@fedora": M{}}, "ours": ours}))) + " -->"})
		if err := n.s.watch.about(context.Background(), "alex/atlas"); err != nil {
			t.Fatal(err)
		}
	}
	whole := M{"whole": true, "old": "a", "new": "b"}

	about("User", M{"browser": whole, "restore@fedora": whole}) // anybody may open an issue that looks like it
	n.stands("somebody's own words", "failed", 0, "browser", "restore@fedora")

	about("Bot", M{"browser": whole, "restore@fedora": M{"whole": false}})
	a := n.stands("one of them is standards'", "failed", 0, "browser", "restore@fedora")
	if got := n.needs(); !slices.Equal(a.Ours, []string{"browser"}) || !strings.HasPrefix(got, "Still to pass: restore@fedora.") {
		t.Errorf("of %v it needs %q", a.Ours, got)
	}

	about("Bot", M{"browser": whole, "restore@fedora": whole})
	n.stands("both are", "standards", 0, "browser", "restore@fedora")
	if n.needs() != "" {
		t.Error("it needs somebody")
	}
	if r := n.theRun(90001); !r.Ours || !r.heldUp() || r.State != "failed" {
		t.Errorf("the night is %+v", r)
	}
	n.must(409, "POST", "repos/alex/atlas/fix", nil, "standards' own")
	for range 100 {
		if len(n.told()) > 1 {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	if got := n.told(); len(got) != 2 || got[1] != "caution atlas: its nightly fails because of standards|browser, restore@fedora passes with the version of the last green night. Nothing of atlas has to be mended." {
		t.Errorf("the pushes are %q", got)
	}
}
