package main

import (
	"bytes"
	"context"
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

// Notify is where pushes go and which. The kinds: `needs`, something waits for the owner (a pull
// request ready to merge, a red main, a failed release); `ci`, a run of a pull request failed;
// `system`, standards itself had trouble; `iphone`, an app can be installed, runs out or cannot be signed.
type Notify struct {
	URL    string            `json:"url"`   // the ntfy topic's address
	Token  string            `json:"token"` // never sent to the page
	Rules  map[string]string `json:"rules"` // needs, ci, system, iphone → instant, batched, off
	Quiet  bool              `json:"quiet"`
	From   string            `json:"from"` // 22:30
	To     string            `json:"to"`
	Zone   string            `json:"zone"`
	Minute int               `json:"minutes"` // how long a batch collects
}

func defaultNotify() Notify {
	return Notify{Rules: map[string]string{"needs": "instant", "ci": "batched", "system": "batched", "iphone": "instant"}, From: "22:00", To: "08:00", Zone: "UTC", Minute: 15}
}

func (n Notify) check() error {
	if n.URL != "" && !strings.HasPrefix(n.URL, "https://") && !strings.HasPrefix(n.URL, "http://") {
		return errors.New("the address of the ntfy topic starts with https://")
	}
	for kind, rule := range n.Rules {
		if kind != "needs" && kind != "ci" && kind != "system" && kind != "iphone" || rule != "instant" && rule != "batched" && rule != "off" {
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
	if r := n.Rules[kind]; r != "" || kind != "iphone" {
		return r
	}
	return "instant"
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
	hub     *Hub // nil where nobody listens

	mu   sync.Mutex
	held []Notice
	next time.Time
}

func newNotifier(store *Store, address string) *Notifier {
	n := &Notifier{store: store, address: address, client: &http.Client{Timeout: 15 * time.Second}}
	var w waiting
	if err := store.load("held.json", &w); err != nil {
		slog.Warn("the pushes that waited cannot be read", "error", err)
	}
	n.held, n.next = w.Held, w.Next
	return n
}

func (n *Notifier) ready(p *Pull) {
	n.say("ready "+pullKey(p.Repo, p.Number)+p.Commit, Notice{Kind: "needs", What: "ready", Mood: "good", Title: fmt.Sprintf("%s #%d is ready", short(p.Repo), p.Number), Text: p.Title,
		Link: fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number), URL: p.URL, Repo: p.Repo, Pull: p.Number, Commit: p.Commit})
}

// main says that a default branch turned red, and that it is green again. `was` is how its last run before
// this one that ended had ended.
func (n *Notifier) main(r Run, was string) {
	x := Notice{Kind: "needs", What: "main", Mood: "bad", Title: short(r.Repo) + ": main is red", Text: n.why(r), Link: fmt.Sprintf("/runs/%s/%d", r.Repo, r.ID), URL: r.URL, Repo: r.Repo, Run: r.ID}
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
	n.say("released "+repo+r.Tag, Notice{Kind: "needs", What: "released", Mood: "good", Title: short(repo) + " " + r.Tag + " is out", Text: "Everything passed, and it is published.", Link: "/repos/" + repo, URL: r.URL, Repo: repo})
}

const news = 24 * time.Hour // what ended before is no news, for a dashboard that reads it for the first time

func (n *Notifier) run(r Run) {
	if !r.Ended.IsZero() && time.Since(r.Ended) > news {
		return
	}
	key, x := fmt.Sprintf("run %d.%d", r.ID, r.Attempt), Notice{Mood: "bad", Text: n.why(r), Link: fmt.Sprintf("/runs/%s/%d", r.Repo, r.ID), URL: r.URL, Repo: r.Repo, Run: r.ID, Pull: r.Pull}
	what := short(r.Repo) + ": " + r.Branch
	if r.Pull > 0 {
		what = fmt.Sprintf("%s #%d", short(r.Repo), r.Pull)
	}
	switch {
	case r.State == "standards":
		x.Kind, x.What, x.Mood, x.Title = "system", "held", "caution", what+" is held up"
		x.Text = strings.TrimSpace(r.Title + "\nNothing of it failed. Standards could not finish: " + strings.Join(r.Incidents, ", "))
	case r.State == "failed" && r.Mode == "release":
		x.Kind, x.What, x.Title = "needs", "release", short(r.Repo)+": a release failed"
	case r.State == "failed" && r.Mode == "nightly":
		x.Kind, x.What, x.Title = "ci", "nightly", short(r.Repo)+": the night failed"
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
	if err != nil || v.Notify.URL == "" {
		return
	}
	switch v.Notify.rule(x.Kind) {
	case "instant":
		if !v.Notify.quietAt(time.Now()) {
			go n.send(v.Notify, x)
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
		slog.Error("the pushes that wait could not be kept", "error", err)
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
	if len(held) == 1 {
		n.send(v.Notify, held[0])
		return
	}
	n.send(v.Notify, inOne(held))
}

// How a push looks: a sign before the title says at a glance what kind of news it is. It is written there, and
// not left to ntfy's tags, which its iPhone app does not draw in what the phone shows. Text is plain: the apps
// show Markdown as it is written.
var signs = map[string]string{"good": "✅", "caution": "⚠️", "bad": "❌"}

// loud is ntfy's priority, 1 to 5: what is wrong and the owner's rings longest, good news does not buzz.
func (x Notice) loud() int {
	switch {
	case x.Mood == "bad" && (x.Kind == "needs" || x.Kind == "iphone"):
		return 4
	case x.What == "green":
		return 2
	}
	return 3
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
	out := Notice{Kind: held[0].Kind, Mood: held[0].Mood, Title: fmt.Sprintf("%d things from CI", len(held)), Text: strings.Join(lines, "\n"), Link: "/"}
	for _, x := range held {
		if x.Mood == "bad" && x.Kind == "needs" {
			out.Kind = "needs"
		}
	}
	return out
}

func (n *Notifier) send(to Notify, p Notice) {
	if err := n.publish(to, p); err != nil {
		slog.Warn("a push was not sent", "title", p.Title, "error", err)
	}
}

func (n *Notifier) publish(to Notify, p Notice) error {
	i := strings.LastIndex(strings.TrimRight(to.URL, "/"), "/")
	if i < len("https://") {
		return errors.New("the address of the ntfy topic has no topic")
	}
	topic := strings.TrimRight(to.URL, "/")[i+1:]
	press := n.address + p.Link // what a press on the push itself opens: where there is something to do
	buttons := []map[string]any{{"action": "view", "label": "Open", "url": n.address + p.Link, "clear": true}}
	if p.Go != nil {
		press = p.Go.URL
		buttons[0]["label"] = "See it"
		buttons = append([]map[string]any{{"action": "view", "label": p.Go.Name, "url": p.Go.URL, "clear": true}}, buttons...)
	}
	if p.URL != "" {
		buttons = append(buttons, map[string]any{"action": "view", "label": "On GitHub", "url": p.URL, "clear": true})
	}
	message := map[string]any{"topic": topic, "title": strings.TrimSpace(signs[p.Mood] + " " + p.Title), "message": p.Text, "click": press, "priority": p.loud(), "actions": buttons}
	body, err := json.Marshal(message)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, to.URL[:i], bytes.NewReader(body))
	if err != nil {
		return err
	}
	if to.Token != "" {
		req.Header.Set("Authorization", "Bearer "+to.Token)
	}
	res, err := n.client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode >= 300 {
		return fmt.Errorf("ntfy answered %d", res.StatusCode)
	}
	return nil
}
