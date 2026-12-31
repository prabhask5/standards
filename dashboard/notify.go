package main

import (
	"crypto/ecdsa"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"slices"
	"strings"
	"sync"
	"time"
)

// Notify is which notifications come, and when. The kinds: `needs`, something waits for the owner (a pull
// request ready to merge, a red main, a failed release) or is theirs to look at now (a new sign-in); `ci`, a run of a pull request failed;
// `system`, standards itself had trouble; `iphone`, an app can be installed, runs out or cannot be signed; `merged`, an
// update of Dependabot's merged by itself.
type Notify struct {
	Rules  map[string]string `json:"rules"` // needs, ci, system, iphone, merged → instant, batched, off
	Quiet  bool              `json:"quiet"`
	From   string            `json:"from"` // 22:30
	To     string            `json:"to"`
	Zone   string            `json:"zone"`
	Minute int               `json:"minutes"` // how long a batch collects
}

func defaultNotify() Notify {
	return Notify{Rules: map[string]string{"needs": "instant", "ci": "batched", "system": "batched", "iphone": "instant", "merged": "batched"}, From: "22:00", To: "08:00", Zone: "UTC", Minute: 15}
}

func (n Notify) check() error {
	for kind, rule := range n.Rules {
		if !slices.Contains([]string{"needs", "ci", "system", "iphone", "merged"}, kind) || rule != "instant" && rule != "batched" && rule != "off" {
			return fmt.Errorf("%s: %s is not a rule", kind, rule)
		}
	}
	if _, err := time.LoadLocation(n.Zone); err != nil {
		return fmt.Errorf("%s is not a time zone", n.Zone)
	}
	for _, t := range []string{n.From, n.To} {
		if _, err := time.Parse("15:04", t); err != nil {
			return fmt.Errorf("%q is not a time of day", t)
		}
	}
	if n.Minute < 1 || n.Minute > 24*60 {
		return errors.New("a batch collects for 1 minute to a day")
	}
	return nil
}

// rule of a kind of push. Settings from before there was the kind say nothing about it.
func (n Notify) rule(kind string) string {
	if r := n.Rules[kind]; r != "" || kind != "iphone" && kind != "merged" {
		return r
	}
	return defaultNotify().Rules[kind]
}

// quietAt says whether the quiet hours hold at a moment. They may pass midnight.
func (n Notify) quietAt(now time.Time) bool {
	if !n.Quiet || n.From == n.To {
		return false
	}
	zone, err := time.LoadLocation(n.Zone)
	if err != nil {
		return false
	}
	at := now.In(zone).Format("15:04")
	if n.From < n.To {
		return at >= n.From && at < n.To
	}
	return at >= n.From || at < n.To
}

// Notifier sends, holds back and batches.
type Notifier struct {
	store   *Store
	address string // the dashboard's own, for the links
	client  *http.Client
	hub     *Hub          // nil where nobody listens
	whose   func() string // the standards repository
	waits   func() int    // how many things need the owner
	pause   time.Duration // before a push service is asked again, and then four times that
	sends   sync.WaitGroup

	mu   sync.Mutex
	held []Notice
	next time.Time

	keys sync.Mutex
	key  *ecdsa.PrivateKey

	apple  *Apple       // Apple's push service, for the relay (apple.go)
	apps   *Apps        // the iPhone apps of the dashboard itself (ringapps.go)
	itself http.Handler // the program's own routes
}

func newNotifier(store *Store, address string) *Notifier {
	n := &Notifier{store: store, address: address, client: &http.Client{Timeout: 15 * time.Second}, whose: func() string { return "" }, waits: func() int { return 0 }, pause: 3 * time.Second, apple: theAppleKey(store), apps: newApps(address)}
	var w waiting
	if err := store.load("held.json", &w); err != nil {
		slog.Warn("the notifications that waited cannot be read", "error", err)
	}
	n.held, n.next = w.Held, w.Next
	return n
}

func (n *Notifier) ready(p *Pull) {
	n.say("ready "+pullKey(p.Repo, p.Number)+p.Commit, Notice{Kind: "needs", What: "ready", Mood: "good", Title: fmt.Sprintf("%s #%d is ready", short(p.Repo), p.Number), Text: p.Title,
		Link: fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number), URL: p.URL, Repo: p.Repo, Pull: p.Number, Commit: p.Commit, Thing: "pull " + pullKey(p.Repo, p.Number)})
}

// merged says that an update of Dependabot's merged by itself.
func (n *Notifier) merged(p *Pull) {
	n.say("merged "+pullKey(p.Repo, p.Number), Notice{Kind: "merged", What: "merged", Mood: "good", Title: fmt.Sprintf("%s #%d merged by itself", short(p.Repo), p.Number), Text: p.Title,
		Link: fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number), URL: p.URL, Repo: p.Repo, Pull: p.Number, Commit: p.Commit, Thing: "pull " + pullKey(p.Repo, p.Number)})
}

// main says that a default branch turned red, and that it is green again. `was` is how its last run before
// this one that ended had ended.
func (n *Notifier) main(r Run, was string) {
	x := Notice{Kind: "needs", What: "main", Mood: "bad", Title: short(r.Repo) + ": main is red", Text: n.why(r), Link: fmt.Sprintf("/runs/%s/%d", r.Repo, r.ID), URL: r.URL, Repo: r.Repo, Run: r.ID, Thing: "main " + r.Repo}
	switch {
	case r.State == "failed":
	case r.State == "passed" && was == "failed":
		x.What, x.Mood, x.Title, x.Text = "green", "good", short(r.Repo)+": main is green again", r.Title
	default:
		return
	}
	n.say("main "+r.Repo+itoa(r.ID)+r.State, x)
}

// released says that a new version is out.
func (n *Notifier) released(repo string, r Release) {
	n.say("released "+repo+r.Tag, Notice{Kind: "needs", What: "released", Mood: "good", Title: short(repo) + " " + r.Tag + " is out", Text: "Everything passed, and it is published.", Link: "/repos/" + repo, URL: r.URL, Repo: repo, Thing: "release " + repo})
}

// signedIn says that a browser came in that was not in before. It is told by its ID, which Settings lists: the word in its
// cookie, and what is kept of that, are in no notice.
func (n *Notifier) signedIn(b Browser) {
	n.say("signin "+b.ID, Notice{Kind: "needs", What: "signin", Mood: "caution", Title: "New sign-in", Text: b.Name + " signed in to standards. If that was not you, sign it out in Settings.",
		Link: "/settings/devices", Thing: "signin " + b.ID})
}

const news = 24 * time.Hour // what ended before is no news, for a dashboard that reads it for the first time

func (n *Notifier) run(r Run) {
	if !r.Ended.IsZero() && time.Since(r.Ended) > news {
		return
	}
	key, x := fmt.Sprintf("run %d.%d", r.ID, r.Attempt), Notice{Mood: "bad", Text: n.why(r), Link: fmt.Sprintf("/runs/%s/%d", r.Repo, r.ID), URL: r.URL, Repo: r.Repo, Run: r.ID, Pull: r.Pull, Thing: "run " + r.Repo + itoa(r.ID)}
	what := short(r.Repo) + ": " + r.Branch
	if r.Pull > 0 {
		what = fmt.Sprintf("%s #%d", short(r.Repo), r.Pull)
		x.Thing = "pull " + pullKey(r.Repo, r.Pull)
	}
	switch {
	case r.State == "standards":
		x.Kind, x.What, x.Mood, x.Title = "system", "held", "caution", what+" is held up"
		x.Text = strings.TrimSpace(r.Title + "\nNothing of it failed. standards could not finish: " + strings.Join(r.Incidents, ", "))
	case r.State == "failed" && r.Mode == "release":
		x.Kind, x.What, x.Title = "needs", "release", short(r.Repo)+": a release failed"
		x.Thing = "release " + r.Repo
	case r.State == "failed" && r.Mode == "nightly":
		x.Kind, x.What, x.Title = "ci", "nightly", short(r.Repo)+": the night failed"
		x.Thing = "night " + r.Repo
	case r.State == "failed" && r.Mode == "pr":
		x.Kind, x.What, x.Title = "ci", "failed", what+" failed"
	default:
		return
	}
	n.say(key, x)
}

// why is the title of a run, and the first of what failed in it.
func (n *Notifier) why(r Run) string {
	lines, more := []string{r.Title}, 0
	if rec := n.store.Record(r.Repo, r.ID); rec != nil {
		for _, j := range rec.Jobs {
			for _, t := range j.Tests {
				if t.Verdict != "failed" && t.Verdict != "timed-out" {
					continue
				}
				if len(lines) > 3 {
					more++
					continue
				}
				lines = append(lines, "✗ "+j.Suite+": "+t.Name)
			}
		}
	}
	if more > 0 {
		lines = append(lines, fmt.Sprintf("and %d more", more))
	}
	return strings.Join(lines, "\n")
}

func short(repo string) string { return repo[strings.LastIndex(repo, "/")+1:] }

func (n *Notifier) say(key string, x Notice) {
	n.mu.Lock()
	defer n.mu.Unlock()
	if !n.store.once(key) {
		return
	}
	n.tell(x)
	v, err := n.store.Settings()
	if err != nil || !n.rings() {
		return
	}
	switch v.Notify.rule(x.Kind) {
	case "instant":
		if !v.Notify.quietAt(time.Now()) {
			n.send(x)
			return
		}
	case "batched":
	default:
		return
	}
	if len(n.held) == 0 {
		n.next = time.Now().Add(time.Duration(v.Notify.Minute) * time.Minute)
	}
	n.held = append(n.held, x)
	n.keep()
}

// waiting is what is held back, on the disk too: a restart at night must not lose what was to come in the
// morning.
type waiting struct {
	Held []Notice  `json:"held"`
	Next time.Time `json:"next"`
}

func (n *Notifier) keep() {
	if err := n.store.save("held.json", waiting{n.held, n.next}); err != nil {
		slog.Error("the notifications that wait could not be kept", "error", err)
	}
}

// flush sends what was held back, as one push, once its time has come and the quiet hours are over.
func (n *Notifier) flush(now time.Time) {
	v, err := n.store.Settings()
	if err != nil || v.Notify.quietAt(now) {
		return
	}
	n.mu.Lock()
	if len(n.held) == 0 || now.Before(n.next) {
		n.mu.Unlock()
		return
	}
	held := n.held
	n.held = nil
	n.keep()
	n.mu.Unlock()
	if key, err := json.Marshal(held); err == nil && !n.store.once("batch "+string(key)) {
		return // another dashboard on the same directory has sent them
	}
	n.send(held...)
}

// A sign before the title says at a glance what kind of news it is. It is part of the title, because a phone draws
// nothing else of a page's own there. The text is plain.
var signs = map[string]string{"good": "✅", "caution": "⚠️", "bad": "❌"}

// loud says whether a phone that saves its battery should be woken for it: for what is wrong and the owner's to mend, and
// for a sign-in, which may be somebody else's.
func (x Notice) loud() bool {
	return x.wakes || x.What == "signin" || x.Mood == "bad" && (x.Kind == "needs" || x.Kind == "iphone")
}

// asOne is what is sent of them.
func asOne(held []Notice) Notice {
	if len(held) == 1 {
		return held[0]
	}
	return inOne(held)
}

// inOne is several in one: it looks like the worst of them, and has a line for each, that one first.
func inOne(held []Notice) Notice {
	rank := []string{"bad", "caution", "good", ""}
	held = slices.Clone(held)
	slices.SortStableFunc(held, func(a, b Notice) int { return slices.Index(rank, a.Mood) - slices.Index(rank, b.Mood) })
	lines := []string{}
	for _, x := range held {
		lines = append(lines, strings.TrimSpace(signs[x.Mood]+" "+x.Title))
	}
	out := Notice{Kind: held[0].Kind, Mood: held[0].Mood, Title: fmt.Sprintf("%d things from CI", len(held)), Text: strings.Join(lines, "\n"), Link: "/", Thing: "collected"}
	for _, x := range held {
		if x.Mood == "bad" && x.Kind == "needs" {
			out.Kind = "needs"
		}
		out.wakes = out.wakes || x.What == "signin"
	}
	return out
}
