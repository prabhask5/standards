package main

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"net/http"
	"slices"
	"strings"
	"testing"
	"time"

	"standards/dashboard/fakegithub"
)

// How soon the dashboard shows what happened: on GitHub, and here.

type M = map[string]any

// connected gives the dashboard an App, so that webhooks are taken.
func (w *world) connected() {
	w.t.Helper()
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		w.t.Fatal(err)
	}
	pair := pem.EncodeToMemory(&pem.Block{Type: "RSA PRIVATE KEY", Bytes: x509.MarshalPKCS1PrivateKey(key)})
	if err := w.s.store.Change(func(v *Settings) error {
		v.App = &App{ID: 1, Slug: "dash", Key: string(pair), WebhookSecret: "FAKE-secret"}
		return nil
	}); err != nil {
		w.t.Fatal(err)
	}
}

// webhook is one of GitHub's, signed.
func (w *world) webhook(kind string, body M) {
	w.t.Helper()
	if body["repository"] == nil {
		body["repository"] = M{"full_name": "alex/atlas"}
	}
	raw, _ := json.Marshal(body)
	m := hmac.New(sha256.New, []byte("FAKE-secret"))
	m.Write(raw)
	req, _ := http.NewRequest("POST", w.web.URL+"/hooks/github", bytes.NewReader(raw))
	req.Header.Set("X-GitHub-Event", kind)
	req.Header.Set("X-Hub-Signature-256", "sha256="+hex.EncodeToString(m.Sum(nil)))
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		w.t.Fatal(err)
	}
	_ = res.Body.Close()
	if res.StatusCode != 202 {
		w.t.Fatalf("the webhook was answered %d", res.StatusCode)
	}
}

func (w *world) known(key string) Pull {
	for _, p := range w.s.pullList() {
		if pullKey(p.Repo, p.Number) == key {
			return p
		}
	}
	return Pull{}
}

func (w *world) theRun(id int64) Run {
	w.t.Helper()
	for _, r := range w.s.allRuns() {
		if r.ID == id {
			return r
		}
	}
	w.t.Fatalf("there is no run %d", id)
	return Run{}
}

func (w *world) asked() (n int) {
	w.fake.Set(func() { n = len(w.fake.Asked) })
	return n
}

// payload is a pull request of the fake's as a webhook carries it, with something changed.
func (w *world) payload(repo string, number int, change M) M {
	out := M{}
	w.fake.Set(func() {
		for k, v := range w.fake.Pull(repo, number) {
			out[k] = v
		}
	})
	out["updated_at"] = time.Now().UTC().Add(time.Minute)
	for k, v := range change {
		out[k] = v
	}
	return out
}

func TestWhatAWebhookSaysIsShownBeforeGitHubIsAsked(t *testing.T) {
	w := signedIn(t)
	w.connected()
	before := w.asked()

	w.webhook("pull_request", M{"action": "edited", "pull_request": w.payload("alex/atlas", 212, M{"title": "Import rows on every core, in order"})})
	if got := w.known("alex/atlas#212"); got.Title != "Import rows on every core, in order" || got.Merge != "failing" || len(got.Checks) == 0 {
		t.Errorf("the new title: %+v", got)
	}
	w.webhook("pull_request", M{"action": "edited", "pull_request": w.payload("alex/atlas", 212, M{"title": "From before", "updated_at": time.Now().Add(-time.Hour)})})
	if got := w.known("alex/atlas#212"); got.Title == "From before" {
		t.Error("a webhook that came late is taken for news")
	}

	const commit = "00000000000000000000000000000000000000aa"
	w.webhook("pull_request", M{"action": "synchronize", "pull_request": w.payload("alex/atlas", 212, M{"mergeable_state": "unknown", "head": M{"ref": "faster-import", "sha": commit}})})
	if got := w.known("alex/atlas#212"); got.Commit != commit || got.CI != "none" || len(got.Checks) != 0 {
		t.Errorf("a new commit still has the old one's checks: %+v", got)
	}
	check := func(id int, name, status string, conclusion any) {
		w.webhook("check_run", M{"action": "created", "check_run": M{"id": id, "name": name, "status": status, "conclusion": conclusion, "head_sha": commit,
			"completed_at": map[bool]any{true: time.Now().UTC(), false: nil}[status == "completed"]}})
	}
	check(500, "ci / unit", "in_progress", nil)
	if got := w.known("alex/atlas#212"); got.CI != "running" || got.Merge != "waiting" {
		t.Errorf("with a check that runs: %s, %s", got.CI, got.Merge)
	}
	check(500, "ci / unit", "completed", "failure")
	check(500, "ci / unit", "in_progress", nil) // out of order
	if got := w.known("alex/atlas#212"); got.CI != "failed" || got.Merge != "failing" {
		t.Errorf("with a check that failed: %s, %s", got.CI, got.Merge)
	}
	check(501, "ci / unit", "in_progress", nil) // it is run again
	if got := w.known("alex/atlas#212"); got.CI != "running" {
		t.Errorf("once it runs again: %s", got.CI)
	}
	w.webhook("status", M{"sha": commit, "context": "standards/review", "state": "success"})
	if got := w.known("alex/atlas#212"); got.Review != "reviewed" {
		t.Errorf("the review is %s", got.Review)
	}

	w.webhook("pull_request", M{"action": "closed", "pull_request": w.payload("alex/atlas", 212, M{"state": "closed"})})
	if got := w.known("alex/atlas#212"); got.Number != 0 {
		t.Error("a pull request that was closed is still among the open ones")
	}
	if r, _ := w.s.known("alex/atlas"); r.OpenPulls != 2 {
		t.Errorf("atlas is said to have %d open pull requests", r.OpenPulls)
	}
	if n := w.asked() - before; n != 0 {
		t.Errorf("GitHub was asked %d things for that", n)
	}
}

func TestARunIsShownAsItGoes(t *testing.T) {
	w := signedIn(t)
	w.connected()
	run := func(id int64, attempt int, status string, conclusion any) {
		w.webhook("workflow_run", M{"action": status, "workflow_run": M{"id": id, "run_attempt": attempt, "path": ".github/workflows/ci.yml", "display_title": "Roads have names", "head_branch": "main",
			"head_sha": "00000000000000000000000000000000000000bb", "event": "push", "status": status, "conclusion": conclusion, "created_at": time.Now().UTC(), "updated_at": time.Now().UTC()}})
	}
	main := func() string { r, _ := w.s.known("alex/atlas"); return r.Main }
	run(99001, 1, "queued", nil)
	if got := w.theRun(99001); got.State != "queued" || main() != "queued" {
		t.Errorf("it is %s, main is %s", got.State, main())
	}
	w.webhook("workflow_job", M{"action": "in_progress", "workflow_job": M{"id": 1, "run_id": 99001, "status": "in_progress"}})
	if got := w.theRun(99001); got.State != "running" {
		t.Errorf("a run with a job that runs is %s", got.State)
	}
	run(99001, 1, "completed", "success")
	run(99001, 1, "in_progress", nil) // out of order
	if got := w.theRun(99001); got.State != "passed" || main() != "passed" {
		t.Errorf("it is %s, main is %s", got.State, main())
	}
	run(99001, 2, "in_progress", nil)
	run(99001, 2, "completed", "failure")
	if got := w.theRun(99001); got.State != "running" || !w.s.watch.queue.waits("alex/atlas!runs") {
		t.Errorf("a failure is said to be the repository's before its record was read: %s", got.State)
	}
	w.webhook("workflow_run", M{"action": "requested", "workflow_run": M{"id": 99002, "path": ".github/workflows/reconcile.yml", "status": "queued"}})
	if slices.ContainsFunc(w.s.allRuns(), func(r Run) bool { return r.ID == 99002 }) {
		t.Error("another workflow's run is among the runs")
	}
}

func TestAnActionIsAnsweredWithoutReadingEverythingAgain(t *testing.T) {
	w := signedIn(t)
	before := w.asked()
	w.must(200, "POST", "pulls/alex/atlas/213/close", nil, `"state":"closed"`)
	if n := w.asked() - before; n != 0 {
		t.Errorf("closing read %d things first", n)
	}
	if w.known("alex/atlas#213").Number != 0 {
		t.Error("it is still among the open ones")
	}
	before = w.asked()
	w.must(200, "POST", "pulls/alex/harbor/41/merge", nil, `"state":"merged"`)
	if n := w.asked() - before; n > 3 {
		t.Errorf("merging read %d things, and only whether it can still merge matters", n)
	}
	var home struct{ Needs []Need }
	if w.ask("GET", "home", nil, &home); slices.ContainsFunc(home.Needs, func(n Need) bool { return n.Kind == "merge" }) {
		t.Error("what was merged still waits for the owner")
	}
}

func TestARunThatWasAskedToGoAgainIsNotTakenBackByAnOldAnswer(t *testing.T) {
	w := signedIn(t)
	red, _ := w.s.known("alex/lantern")
	var said Run
	if code, text := w.ask("POST", "runs/alex/lantern/"+itoa(red.MainRun)+"/rerun-failed", nil, &said); code != 200 || said.State != "queued" || said.Attempt != 2 {
		t.Fatalf("the answer is %d %s", code, text)
	}
	if r, _ := w.s.known("alex/lantern"); r.Main != "queued" {
		t.Errorf("main is still %s", r.Main)
	}
	if err := w.s.watch.runs(context.Background(), "alex/lantern"); err != nil { // GitHub has not begun it yet
		t.Fatal(err)
	}
	if got := w.theRun(red.MainRun); got.State != "queued" || got.Attempt != 2 {
		t.Errorf("GitHub's old answer made it %s, attempt %d", got.State, got.Attempt)
	}
	going := w.fake.Going
	w.must(200, "POST", "runs/alex/atlas/"+itoa(going)+"/cancel", nil, `"stopping":true`)
	if err := w.s.watch.runs(context.Background(), "alex/atlas"); err != nil {
		t.Fatal(err)
	}
	if got := w.theRun(going); !got.Stopping || got.State != "running" {
		t.Errorf("a run that is being cancelled is %+v", got)
	}
	w.fake.Set(func() { x := w.fake.Run("alex/atlas", going); x["status"], x["conclusion"] = "completed", "cancelled" })
	_ = w.s.watch.runs(context.Background(), "alex/atlas")
	if got := w.theRun(going); got.Stopping || got.State != "cancelled" {
		t.Errorf("a cancelled run is %+v", got)
	}
}

func TestAnAnswerThatWasUnderWayDoesNotUndoWhatCameMeanwhile(t *testing.T) {
	w := signedIn(t)
	w.connected()
	news := w.payload("alex/atlas", 212, M{"title": "The newer title"})
	once := true
	w.fake.Set(func() {
		w.fake.Before = func(path string) {
			if once && path == "repos/alex/atlas/pulls/212" {
				once = false
				w.s.watch.sawPull("alex/atlas", ofJSON[ghPull](news))
			}
		}
	})
	w.s.watch.one(context.Background(), "alex/atlas#212")
	if got := w.known("alex/atlas#212").Title; got != "The newer title" {
		t.Errorf("the older answer won: %q", got)
	}
	if !w.s.watch.queue.waits("alex/atlas#212") {
		t.Error("and nobody looks again")
	}
}

func ofJSON[T any](v any) (out T) {
	raw, _ := json.Marshal(v)
	_ = json.Unmarshal(raw, &out)
	return out
}

func TestALookFindsWhatNoWebhookSaid(t *testing.T) {
	w := signedIn(t)
	w.fake.Set(func() {
		w.fake.Pull("alex/atlas", 212)["title"], w.fake.Pull("alex/atlas", 212)["updated_at"] = "Another title", time.Now().UTC()
		w.fake.Pull("alex/atlas", 211)["state"] = "closed"
		x := w.fake.Run("alex/atlas", w.fake.Going)
		x["status"], x["conclusion"] = "completed", "cancelled"
	})
	before := w.asked()
	w.s.watch.one(context.Background(), "alex/atlas"+keyLook)
	if got := w.known("alex/atlas#212").Title; got != "Another title" {
		t.Errorf("the title is %q", got)
	}
	if w.known("alex/atlas#211").Number != 0 || w.theRun(w.fake.Going).State != "cancelled" {
		t.Error("something is as it was")
	}
	// The two lists, and three things for each of the two pull requests that changed or go on.
	if n := w.asked() - before; n > 8 {
		t.Errorf("one look asked %d things", n)
	}
}

// GitHub calls a run failed in which it found no machine for a job, also when that job was tried again and passed.
func TestMainIsNotRedForAJobThatWasLostAndPassedOnAnotherMachine(t *testing.T) {
	w := signedIn(t)
	id := w.repo("alex/harbor").MainRun
	r := w.theRun(id)
	if r.State != "passed" {
		t.Fatalf("it begins as %s", r.State)
	}
	now := time.Now().UTC()
	r.State = "failed" // as GitHub says it
	w.fake.Set(func() {
		w.fake.Job(id, M{"name": "ci / mac", "status": "completed", "conclusion": "cancelled", "created_at": now, "started_at": now, "completed_at": now.Add(15 * time.Minute), "runner_name": ""})
		w.fake.Job(id, M{"name": "ci / again (mac)", "status": "completed", "conclusion": "success", "created_at": now, "started_at": now, "completed_at": now.Add(time.Minute), "runner_name": "GitHub Actions 5"})
	})
	if got := w.s.watch.record(t.Context(), r); got.State != "passed" {
		t.Errorf("it is %s", got.State)
	}
	w.fake.Set(func() {
		w.fake.Job(id, M{"name": "ci / publish", "status": "completed", "conclusion": "failure", "created_at": now, "started_at": now, "completed_at": now.Add(time.Minute), "runner_name": "GitHub Actions 6"})
	})
	w.s.gh.reconnect()
	if got := w.s.watch.record(t.Context(), r); got.State != "failed" {
		t.Errorf("its release stopped, and it is %s", got.State)
	}
}

// A run that was cancelled lists jobs that never had a machine as begun when they were made, and what it had not
// come to at all with an end before that.
func TestAJobThatNeverHadAMachineDidNotRun(t *testing.T) {
	w := signedIn(t)
	id := w.fake.Going
	made := time.Now().UTC().Add(-40 * time.Minute).Truncate(time.Second)
	w.fake.Set(func() {
		x := w.fake.Run("alex/atlas", id)
		x["status"], x["conclusion"], x["updated_at"] = "completed", "cancelled", made.Add(35*time.Minute)
		w.fake.Job(id, M{"name": "ci / mac", "status": "completed", "conclusion": "cancelled", "created_at": made, "started_at": made, "completed_at": made.Add(35 * time.Minute), "runner_name": ""})
		for _, name := range []string{"ci / publish", "ci / again (${{ matrix.job.id }})"} {
			w.fake.Job(id, M{"name": name, "status": "completed", "conclusion": "cancelled", "created_at": made, "started_at": made, "completed_at": made.Add(-time.Second), "runner_name": nil})
		}
	})
	jobs, err := w.s.watch.jobs(context.Background(), "alex/atlas", id)
	if err != nil {
		t.Fatal(err)
	}
	seen := map[string]Job{}
	for _, j := range jobs {
		seen[j.Name] = j
	}
	mac, there := seen["ci / mac"]
	if !there || !mac.Started.IsZero() || mac.Ended.Sub(mac.Queued) != 35*time.Minute {
		t.Errorf("the one that waited is %+v", mac)
	}
	if len(seen) != len(jobs) || seen["ci / publish"].Name != "" || seen["ci / again (${{ matrix.job.id }})"].Name != "" {
		t.Errorf("what never was is listed: %+v", jobs)
	}
	if done := seen["ci / static"]; done.Started.IsZero() {
		t.Errorf("one that ran has no start: %+v", done)
	}
}

// past is the merged and closed pull requests as the page gets them, "atlas#210 merged" and so on.
func (w *world) past(query string) (all []string, total int) {
	w.t.Helper()
	var got struct {
		Total int
		Pulls []Pull
	}
	if code, text := w.ask("GET", "pulls/past?"+query, nil, &got); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	for _, p := range got.Pulls {
		all = append(all, short(p.Repo)+"#"+itoa(int64(p.Number))+" "+p.State)
	}
	return all, got.Total
}

func TestWhatEndedIsListedInTheOrderItEnded(t *testing.T) {
	w := signedIn(t)
	w.connected()
	first := []string{"lantern#87 merged", "atlas#210 merged", "harbor#40 merged", "standards#12 merged", "atlas#207 closed", "atlas#150 merged"}
	if got, total := w.past(""); !slices.Equal(got, first) || total != 6 { // 150 is the last that somebody wrote under, and the first that ended
		t.Errorf("%d: %v", total, got)
	}
	if got, total := w.past("repo=alex/atlas&most=2"); !slices.Equal(got, []string{"atlas#210 merged", "atlas#207 closed"}) || total != 3 {
		t.Errorf("of one repository, %d: %v", total, got)
	}

	before := w.asked()
	w.must(200, "POST", "pulls/alex/harbor/41/merge", nil, `"state":"merged"`)
	w.webhook("pull_request", M{"action": "closed", "pull_request": w.payload("alex/atlas", 213, M{"state": "closed", "closed_at": time.Now().Add(time.Second)})})
	if got, _ := w.past("most=3"); !slices.Equal(got, []string{"atlas#213 closed", "harbor#41 merged", "lantern#87 merged"}) {
		t.Errorf("after a merge here and a close there: %v", got)
	}
	if n := w.asked() - before; n > 3 {
		t.Errorf("which asked GitHub %d things", n)
	}
	w.must(200, "POST", "pulls/alex/atlas/207/reopen", nil, `"state":"open"`)
	if got, total := w.past("repo=alex/atlas"); slices.Contains(got, "atlas#207 closed") || total != 3 || w.known("alex/atlas#207").Number == 0 {
		t.Errorf("one that was opened again is among those that ended: %v", got)
	}
}

func TestWhatEndedWithoutAWebhookIsFoundAndTheRestIsNotReadAgain(t *testing.T) {
	w := signedIn(t)
	w.fake.Set(func() {
		for n := range 250 { // more than GitHub gives at once
			at := w.fake.Now.Add(-time.Duration(1000+n) * time.Hour)
			p := M{}
			for k, v := range w.fake.Pull("alex/harbor", 40) {
				p[k] = v
			}
			p["number"], p["closed_at"], p["merged_at"], p["updated_at"] = 1000+n, at, at, at
			w.fake.Add("alex/harbor", p)
		}
		w.fake.Pull("alex/atlas", 211)["state"], w.fake.Pull("alex/atlas", 211)["closed_at"] = "closed", time.Now().UTC()
	})
	w.s.watch.state.Whole["alex/harbor"] = false // as on the first round
	w.s.watch.one(context.Background(), "alex/harbor"+keyPast)
	if _, total := w.past("repo=alex/harbor"); total != 251 {
		t.Errorf("harbor has %d of 251", total)
	}
	before := w.asked()
	w.s.watch.one(context.Background(), "alex/harbor"+keyPast)
	if n := w.asked() - before; n != 1 {
		t.Errorf("reading it again asked %d things", n)
	}
	w.s.watch.one(context.Background(), "alex/atlas"+keyLook)
	if !w.s.watch.queue.waits("alex/atlas" + keyPast) {
		t.Fatal("nobody asks how it ended")
	}
	w.s.watch.one(context.Background(), "alex/atlas"+keyPast)
	if got, _ := w.past("most=1"); !slices.Equal(got, []string{"atlas#211 closed"}) {
		t.Errorf("the last that ended is %v", got)
	}
}

func TestHowOftenItLooks(t *testing.T) {
	for _, c := range []struct {
		pages int
		heard bool
		left  int
		want  time.Duration
	}{{1, false, 5000, 7 * time.Second}, {1, true, 5000, 20 * time.Second}, {0, false, 5000, time.Minute}, {3, false, 2000, time.Minute}, {3, false, 400, 5 * time.Minute}} {
		if got := pace(c.pages, c.heard, c.left); got != c.want {
			t.Errorf("%+v: %s", c, got)
		}
	}
	g := newGitHub("https://example.com", "FAKE", nil)
	if g.left() != 5000 {
		t.Error("nothing is known, and it looks seldom")
	}
	g.spent(http.Header{"X-Ratelimit-Remaining": {"12"}, "X-Ratelimit-Reset": {itoa(time.Now().Add(time.Hour).Unix())}})
	g.spent(http.Header{"X-Ratelimit-Remaining": {"4999"}, "X-Ratelimit-Reset": {itoa(time.Now().Add(time.Hour).Unix())}, "X-Ratelimit-Resource": {"graphql"}})
	if g.left() != 12 {
		t.Errorf("%d are said to be left", g.left())
	}
}

func TestMergingWaitsUntilGitHubKnowsWhetherItCan(t *testing.T) {
	w := signedIn(t)
	w.fake.Set(func() { w.fake.Pull("alex/harbor", 41)["mergeable_state"] = "unknown" })
	w.s.watch.one(context.Background(), "alex/harbor#41")
	if got := w.known("alex/harbor#41").Merge; got != "checking" {
		t.Fatalf("it is %q while GitHub works it out", got)
	}
	n := 0
	w.fake.Set(func() {
		w.fake.Before = func(path string) {
			if strings.HasSuffix(path, "harbor/pulls/41") {
				if n++; n == 2 {
					w.fake.Pull("alex/harbor", 41)["mergeable_state"] = "clean"
				}
			}
		}
	})
	w.must(200, "POST", "pulls/alex/harbor/41/merge", nil, `"state":"merged"`)
}

func TestWhatIsQuarantinedHereIsShownAtOnce(t *testing.T) {
	w := signedIn(t)
	const test = "unit::import::keeps_the_order"
	look := func() *Held {
		var l TestLine
		w.ask("GET", "tests/alex/atlas?test="+test, nil, &l)
		return l.Held
	}
	if look() != nil {
		t.Fatal("it is quarantined already")
	}
	w.must(200, "POST", "tests/alex/atlas", M{"test": test, "held": true}, "ok")
	if look() == nil {
		t.Error("the page says that it still decides")
	}
	w.must(200, "GET", "tests?find=keeps_the_order", nil, `"held"`)
	w.must(200, "POST", "tests/alex/atlas", M{"test": test, "held": false}, "ok")
	if look() != nil {
		t.Error("the page says that it is still quarantined")
	}
}

func TestWhyWebhooksDoNotArrive(t *testing.T) {
	w := signedIn(t)
	if h := w.s.watch.hooks(context.Background()); h.App || h.Trouble != "" {
		t.Errorf("a token has webhooks: %+v", h)
	}
	w.connected()
	w.s.gh.token = ""
	sent := func(code int, status string) []fakegithub.M {
		return []fakegithub.M{{"delivered_at": time.Now(), "status_code": code, "status": status}}
	}
	for _, c := range []struct {
		sent   []fakegithub.M
		events []string
		says   string
	}{
		{nil, hookEvents, "has not sent a webhook yet"},
		{sent(302, "Found"), hookEvents, "asks them to sign in (302)"},
		{sent(401, "Unauthorized"), hookEvents, "secret"},
		{sent(0, "failed to connect to host"), hookEvents, "failed to connect"},
		{sent(530, ""), hookEvents, "530"},
		{sent(202, "OK"), hookEvents[1:], hookEvents[0]},
		{sent(202, "OK"), hookEvents, ""},
	} {
		w.fake.Set(func() { w.fake.Sent, w.fake.Events = c.sent, c.events })
		if h := w.s.watch.hooks(context.Background()); !h.App || !strings.Contains(h.Trouble, c.says) || c.says == "" && h.Trouble != "" {
			t.Errorf("%v: %q", c.sent, h.Trouble)
		}
	}
}

func TestTheQueueReadsAThingOnceAndNeverTwiceAtATime(t *testing.T) {
	q, ctx := newQueue(), context.Background()
	for range 1000 {
		q.add("a")
	}
	q.add("b")
	if got, _ := q.take(ctx); got != "a" {
		t.Fatalf("the first is %q", got)
	}
	q.add("a") // while it is read
	if got, _ := q.take(ctx); got != "b" {
		t.Fatalf("then comes %q", got)
	}
	q.done("b")
	short, cancel := context.WithTimeout(ctx, 20*time.Millisecond)
	defer cancel()
	if got, ok := q.take(short); ok {
		t.Fatalf("%q is read twice at once", got)
	}
	q.done("a")
	if got, _ := q.take(ctx); got != "a" {
		t.Fatalf("what was asked for meanwhile is lost: %q", got)
	}
}

// GitHub keeps the record of every attempt. A run that failed and passed when it was started again is green.
func TestARunThatPassedWhenItWasStartedAgainIsGreen(t *testing.T) {
	w := signedIn(t)
	red, _ := w.s.known("alex/lantern")
	if red.Main != "failed" {
		t.Fatalf("main is %s to begin with", red.Main)
	}
	w.fake.Again("alex/lantern", red.MainRun)
	look := func() {
		t.Helper()
		if err := w.s.watch.runs(context.Background(), "alex/lantern"); err != nil {
			t.Fatal(err)
		}
		r, _ := w.s.known("alex/lantern")
		if got := w.theRun(red.MainRun); r.Main != "passed" || got.State != "passed" || got.Failed != 0 || !got.Recorded {
			t.Errorf("main is %s, the run %+v", r.Main, got)
		}
		if rec := w.s.store.Record("alex/lantern", red.MainRun); rec == nil || rec.Outcome != "passed" {
			t.Errorf("the record that is kept is an older attempt's: %+v", rec)
		}
	}
	look()
	// What an earlier dashboard kept wrong is mended.
	w.s.watch.state.mu.Lock()
	for i, r := range w.s.watch.state.Runs["alex/lantern"] {
		if r.ID == red.MainRun {
			w.s.watch.state.Runs["alex/lantern"][i].State = "failed"
		}
	}
	w.s.watch.state.mu.Unlock()
	look()
}

// A mistake in tests/ci.toml, or a version of standards that no longer knows a key: nothing runs, and why is only in
// what the plan said of itself.
func TestARunThatCouldNotBePlannedSaysWhy(t *testing.T) {
	w := signedIn(t)
	w.connected()
	why := "release.without: unknown key (allowed: binaries, crates)"
	w.ci(431, 83001, M{"status": "completed", "conclusion": "failure", "updated_at": time.Now().UTC()}, "plan=failure", "required=failure")
	w.fake.Set(func() {
		for _, j := range w.fake.Jobs(83001) {
			w.fake.Notes(j["id"].(int64), M{"annotation_level": "failure", "message": "Process completed with exit code 2."},
				M{"annotation_level": "warning", "message": "a warning"}, M{"annotation_level": "failure", "path": "tests/ci.toml", "message": why + "\n"})
		}
	})
	var is Detail
	if w.ask("GET", "runs/alex/atlas/83001", nil, &is); !slices.Equal(is.Unplanned, []string{why}) {
		t.Errorf("it says %q", is.Unplanned)
	}
	w.ci(432, 83002, M{"status": "completed", "conclusion": "failure", "updated_at": time.Now().UTC()}, "plan=success", "unit=failure", "required=failure")
	var other Detail
	if w.ask("GET", "runs/alex/atlas/83002", nil, &other); other.ID != 83002 || len(other.Unplanned) != 0 {
		t.Errorf("one whose tests failed says %q", other.Unplanned)
	}
}

func TestTheJobsOfARunThatIsOverAreAskedForOnce(t *testing.T) {
	w := signedIn(t)
	w.connected()
	now := time.Now().UTC()
	asked := func(id int64) (n int) {
		w.fake.Set(func() {
			for _, c := range w.fake.Asked {
				if strings.HasPrefix(c, "GET repos/alex/atlas/actions/runs/"+itoa(id)+"/jobs") {
					n++
				}
			}
		})
		return n
	}
	for id, c := range map[int64]struct {
		ended time.Duration
		again int
	}{82001: {time.Hour, 0}, 82002: {time.Second, 2}} {
		w.ci(400+int(id%10), id, M{"status": "completed", "conclusion": "success", "updated_at": now.Add(-c.ended)}, "plan=success", "required=success")
		reads := func() {
			var is Detail
			if w.ask("GET", "runs/alex/atlas/"+itoa(id), nil, &is); len(is.Jobs) != 2 {
				t.Errorf("it has %d jobs", len(is.Jobs))
			}
		}
		reads()
		was := asked(id)
		reads()
		reads()
		if got := asked(id) - was; got != c.again {
			t.Errorf("a run that ended %s ago: asked again %d times", c.ended, got)
		}
	}
}
