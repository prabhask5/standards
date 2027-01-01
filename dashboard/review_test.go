package main

import (
	"context"
	"slices"
	"strings"
	"testing"
	"time"
)

// reviewing is a dashboard whose App may write checks and whose owner has the review on.
func reviewing(t *testing.T, there ...func(w *world)) *world {
	w := signedIn(t)
	w.asApp("write")
	for _, f := range there { // what is at GitHub before it looks
		f(w)
	}
	w.lives()
	w.must(200, "PUT", "settings/review", M{"on": true}, `"review":true`)
	return w
}

// lives has it read what a webhook says has changed.
func (w *world) lives() {
	ctx, stop := context.WithCancel(context.Background())
	w.t.Cleanup(stop)
	go w.s.watch.run(ctx)
}

// forgets has it look at every change anew. What GitHub was told stays known.
func (w *world) forgets() {
	w.s.watch.weighed.Range(func(k, _ any) bool {
		if !strings.HasPrefix(k.(string), "said ") {
			w.s.watch.weighed.Delete(k)
		}
		return true
	})
}

func (w *world) head(key string) string { w.t.Helper(); return w.known(key).Commit }

// files gives a pull request of the fake a change of so many lines of code.
func (w *world) lines(repo string, number, code int, file string) {
	w.fake.Set(func() {
		p := w.fake.Pull("alex/"+repo, number)
		p["additions"], p["deletions"], p["changed_files"] = code, 0, 1
		w.fake.Changes(repo, number, M{"filename": file, "status": "modified", "additions": code, "deletions": 0, "patch": "@@"})
	})
}

// commented has a pull request's review said, and the webhook that tells of it.
func (w *world) commented(repo string, number int, commit, is, by string, findings ...M) {
	w.t.Helper()
	w.fake.Set(func() { w.fake.Said(repo, number, commit, is, by, findings...) })
	w.webhook("issue_comment", M{"action": "created", "repository": M{"full_name": "alex/" + repo}, "issue": M{"number": number, "pull_request": M{}}, "comment": M{"body": reviewMark}})
}

func (w *world) stands(key, merge string) Pull {
	w.t.Helper()
	waitFor(w.t, key+" comes to be "+merge, func() bool { return w.known(key).Merge == merge })
	return w.known(key)
}

// says is what the last check of the review on a commit is.
func (w *world) checked(commit string) (last string) {
	w.fake.Set(func() {
		for _, c := range w.fake.ChecksOf(commit) {
			if c["name"] == reviewCheck {
				last = c["output"].(M)["title"].(string)
				if c["conclusion"] != "success" {
					last = "waits: " + last
				}
			}
		}
	})
	return last
}

func (w *world) saysOf(commit, what string) {
	w.t.Helper()
	waitFor(w.t, "GitHub is told: "+what, func() bool { return w.checked(commit) == what })
}

const harbor = "alex/harbor#41"

func TestAReviewIsReadFromTheCommentOfSomebodyWhoMayWrite(t *testing.T) {
	const commit = "1111111111111111111111111111111111111111"
	body := reviewMark + "\n" + reviewSaid + `{"v":1,"head":"` + commit + `","is":"done","findings":[{"text":"a -\u002d> b","state":"odd"}]} -->` + "\n### Review"
	r := reviewIn(body, "OWNER")
	if r == nil || r.Commit != commit || r.Is != "open" || r.Findings[0].Text != "a --> b" || r.Agent == "" {
		t.Fatalf("%+v", r)
	}
	for what, x := range map[string][2]string{
		"a stranger's":        {body, "NONE"},
		"a contributor's":     {body, "CONTRIBUTOR"},
		"one from before":     {reviewMark + "\n### Review\n\nFine.", "OWNER"},
		"one that is cut off": {strings.Replace(body, " -->", "", 1), "OWNER"},
		"one quoted":          {"> " + body, "OWNER"},
		"no commit":           {strings.Replace(body, commit, "main", 1), "OWNER"},
	} {
		if reviewIn(x[0], x[1]) != nil {
			t.Errorf("%s is taken for a review", what)
		}
	}
	if reviewIn(strings.ReplaceAll(body, "\n", "\r\n"), "MEMBER") == nil {
		t.Error("GitHub's own line ends are not read")
	}
}

func TestWithoutTheSwitchNothingIsHeld(t *testing.T) {
	w := signedIn(t)
	w.asApp("write")
	w.lives()
	w.lines("harbor", 41, 200, "src/retry.rs")
	w.commented("harbor", 41, w.head(harbor), "open", "OWNER", M{"text": "wrong", "state": "open"})
	waitFor(t, "the review is no reason to wait", func() bool { p := w.known(harbor); return p.Review == "none" && p.Merge == "ready" })
	if got := w.checked(w.head(harbor)); got != "" {
		t.Errorf("GitHub was told %q", got)
	}
}

func TestAChangeWaitsForItsReview(t *testing.T) {
	w := reviewing(t)
	commit := w.head(harbor)
	w.lines("harbor", 41, 200, "src/retry.rs")
	w.fake.Set(func() { w.fake.Forget("harbor", 41) })
	w.forgets()
	w.s.watch.poke(harbor)
	if p := w.stands(harbor, "review"); p.Review != "due" || p.CI != "passed" {
		t.Errorf("%+v", p)
	}
	w.saysOf(commit, "waits: Waiting for a review by fresh agents")
	w.must(409, "POST", "pulls/alex/harbor/41/merge", nil, "No fresh agent has reviewed it")

	w.commented("harbor", 41, commit, "open", "OWNER", M{"text": "wrong", "state": "open", "severity": "must"}, M{"text": "small", "state": "left"})
	if p := w.stands(harbor, "finding"); p.Findings != 1 {
		t.Errorf("%+v", p)
	}
	w.saysOf(commit, "waits: 1 finding is open")
	w.must(409, "POST", "pulls/alex/harbor/41/merge", nil, "A finding of its review is open")

	w.commented("harbor", 41, commit, "done", "NONE") // (in the place of the real one, here)
	w.stands(harbor, "review")
	w.commented("harbor", 41, commit, "done", "OWNER", M{"text": "wrong", "state": "fixed"})
	if p := w.stands(harbor, "ready"); p.Review != "reviewed" {
		t.Errorf("%+v", p)
	}
	w.saysOf(commit, "Reviewed by fresh agents")
	var page PullPage
	w.ask("GET", "pulls/alex/harbor/41", nil, &page)
	if page.Review == nil || !page.Review.Current || page.Review.Findings[0].State != "fixed" || slices.ContainsFunc(page.Talk, func(s Said) bool { return s.Kind == "agent-review" }) {
		t.Errorf("the page: %+v", page.Review)
	}
	w.must(200, "POST", "pulls/alex/harbor/41/merge", nil, `"merged"`)
}

func TestWhatNeedsNoReview(t *testing.T) {
	for what, x := range map[string]struct {
		lines int
		file  string
		bot   string
		by    string
		due   bool
	}{
		"a small change":                {10, "a.go", "", "", false},
		"one line more":                 {11, "a.go", "", "", true},
		"prose":                         {900, "docs/a.md", "", "", false},
		"a lock file":                   {900, "web/package-lock.json", "", "", false},
		"a style":                       {60, "web/a.css", "", "", true},
		"Dependabot's":                  {900, "a.go", dependabot, dependabot, false},
		"Dependabot's with an agent in": {900, "a.go", dependabot, "x", true},
		"the dashboard's own App's":     {900, "a.go", "dash[bot]", "dash[bot]", false},
		"… and one of nobody's":         {900, "a.go", dependabot, "", true},
		"an agent's that is an App":     {900, "a.go", "claude[bot]", "claude[bot]", true},
	} {
		t.Run(what, func(t *testing.T) {
			w := reviewing(t, func(w *world) {
				w.lines("harbor", 41, x.lines, x.file)
				w.fake.Set(func() {
					w.fake.Forget("harbor", 41)
					if p := w.fake.Pull("alex/harbor", 41); x.bot != "" {
						p["user"] = M{"login": x.bot, "type": "Bot"}
						p["commits"] = []M{{"sha": "a", "author": M{"login": x.bot, "type": "Bot"}}, {"sha": "b"}}
						if x.by != "" {
							p["commits"].([]M)[1]["author"] = M{"login": x.by}
						}
					}
				})
			})
			w.s.watch.poke(harbor)
			w.stands(harbor, map[bool]string{true: "review", false: "ready"}[x.due])
			w.saysOf(w.head(harbor), map[bool]string{true: "waits: Waiting for a review by fresh agents", false: "No review needed"}[x.due])
		})
	}
}

func TestAReviewHoldsWhenGitHubTakesInTheBaseAndNotForMore(t *testing.T) {
	const next, theirs = "2222222222222222222222222222222222222222", "3333333333333333333333333333333333333333"
	for what, x := range map[string]struct {
		by       string
		unmerged bool
		unsigned bool
		holds    bool
	}{"Update branch": {"web-flow", false, false, true}, "a merge somebody made": {"alex", false, false, false}, "another branch taken in": {"web-flow", true, false, false}, "one that only says it is GitHub's": {"web-flow", false, true, false}} {
		t.Run(what, func(t *testing.T) {
			w := reviewing(t)
			w.lines("harbor", 41, 200, "src/retry.rs")
			old := w.head(harbor)
			w.stands(harbor, "ready")
			w.fake.Set(func() {
				w.fake.Merges[next] = M{"sha": next, "commit": M{"verification": M{"verified": !x.unsigned}}, "committer": M{"login": x.by}, "parents": []M{{"sha": old}, {"sha": theirs}}}
				w.fake.Unmerged[theirs] = x.unmerged
				w.fake.Pull("alex/harbor", 41)["head"].(M)["sha"] = next
				w.fake.Pass(next)
			})
			w.s.watch.poke(harbor)
			waitFor(t, "the new commit is seen", func() bool { p := w.known(harbor); return p.Commit == next && p.CI == "passed" })
			w.stands(harbor, map[bool]string{true: "ready", false: "review"}[x.holds])
		})
	}
}

func TestTheOwnerAloneMergesWithoutOne(t *testing.T) {
	w := reviewing(t)
	w.s.watch.pause = time.Millisecond
	w.lines("harbor", 41, 200, "src/retry.rs")
	w.must(409, "POST", "pulls/alex/harbor/41/merge-unreviewed", nil, "press Merge")
	w.fake.Set(func() { w.fake.Forget("harbor", 41) })
	w.s.watch.poke(harbor)
	w.stands(harbor, "review")
	commit := w.head(harbor)

	a := w.letIn()
	// An app does both with the passcode, each time; a token alone does neither, and turning it on takes none.
	a.gets(403, "POST", "pulls/alex/harbor/41/merge-unreviewed", nil, `"needs_proof"`)
	a.gets(403, "POST", "pulls/alex/harbor/41/merge-unreviewed", proving(notIt, M{"commit": commit}), `"wrong_passcode"`)
	a.gets(409, "POST", "pulls/alex/harbor/41/merge-unreviewed", proving(thePasscode, M{"commit": strings.Repeat("9", 40)}), "")
	a.gets(400, "POST", "pulls/alex/harbor/41/merge-unreviewed", proving(thePasscode, nil), "which commit")
	a.gets(403, "PUT", "settings/review", M{"on": false}, `"needs_proof"`)
	for _, body := range []string{`{"on":false} x`, `{"on":false}{}`, `{"on":false} {"on":true}`, `{"ON":false}`, `{"on":true,"on":false}`} {
		res, said := w.plain("PUT", address("settings/review"), M{"Authorization": "Bearer " + a.token, "Content-Type": "application/json"}, body)
		if res.StatusCode != 400 && res.StatusCode != 403 || !must(w.s.store.Settings()).Review {
			t.Errorf("%s was answered %d %s", body, res.StatusCode, said)
		}
	}
	a.gets(403, "PUT", "settings/review", proving(notIt, M{"on": false}), `"wrong_passcode"`)
	a.gets(200, "PUT", "settings/review", M{"on": true}, `"review":true`)
	a.gets(200, "PUT", "settings/review", proving(thePasscode, M{"on": false}), `"review":false`)
	a.gets(403, "PUT", "settings/review", M{"on": false}, `"needs_proof"`)
	a.gets(200, "PUT", "settings/review", proving(thePasscode, M{"on": true}), `"review":true`) // (one that was not asked for does no harm)
	// It is stopped while its passcode waits: that is the end of a token, and nothing was done.
	b := w.app("Pocket")
	w.s.guard.one.Lock()
	answer := make(chan string)
	go func() {
		_, _, text := b.send("PUT", "settings/review", proving(thePasscode, M{"on": false}), "", nil)
		answer <- text
	}()
	time.Sleep(200 * time.Millisecond)
	if _, err := w.s.stop(b.id); err != nil {
		t.Error(err)
	}
	w.s.guard.one.Unlock()
	if text := <-answer; !strings.Contains(text, `"signed_out"`) || !must(w.s.store.Settings()).Review {
		t.Errorf("one that was stopped was answered %s", text)
	}
	w.must(400, "PUT", "settings/review", M{}, "Say whether")
	w.must(409, "POST", "pulls/alex/atlas/212/merge-unreviewed", nil, "Its CI failed")
	w.must(409, "POST", "pulls/alex/harbor/41/merge-unreviewed", M{"commit": strings.Repeat("9", 40)}, "")
	if w.fake.Did("PUT repos/alex/harbor/pulls/41/merge") {
		t.Fatal("it was merged by somebody else, or as something else than was shown")
	}
	w.fake.Set(func() { w.fake.Refuse = 2 }) // GitHub has not counted the check yet
	a.gets(200, "POST", "pulls/alex/harbor/41/merge-unreviewed", proving(thePasscode, M{"commit": commit}), `"merged"`)
	if got := w.checked(commit); got != "Merged by the owner as it is" {
		t.Errorf("GitHub was told %q", got)
	}
	w.must(200, "GET", "audit", nil, "merge without a review")
	// An app that did not hear it sends it again.
	a.gets(409, "POST", "pulls/alex/harbor/41/merge-unreviewed", proving(thePasscode, M{"commit": commit}), "It is merged already.")
	w.must(409, "POST", "pulls/alex/harbor/41/merge", nil, "It is merged already.")
}

func TestAnAgentDoesNotGetPastTheReviewByMergeAnyway(t *testing.T) {
	w := reviewing(t)
	w.lines("atlas", 211, 200, "src/a.rs")
	w.fake.Set(func() {
		w.fake.Pull("alex/atlas", 211)["commits"] = []M{{"sha": "b", "author": M{"login": "x", "type": "User"}}}
	})
	w.forgets()
	w.s.watch.poke("alex/atlas#211")
	waitFor(t, "its review is due", func() bool { return w.known("alex/atlas#211").Review == "due" })
	w.must(200, "PUT", "settings/merge-anyway", M{"on": true}, "")
	a := w.letIn()
	a.gets(409, "POST", "pulls/alex/atlas/211/merge-anyway", nil, "only the owner")
	w.must(200, "POST", "pulls/alex/atlas/211/merge-anyway", nil, `"merged"`)
}

func TestTheOwnerIsAskedOnce(t *testing.T) {
	w := reviewing(t)
	w.lines("harbor", 41, 200, "src/retry.rs")
	w.fake.Set(func() { w.fake.Forget("harbor", 41) })
	w.s.watch.poke(harbor)
	p := w.stands(harbor, "review")
	home := func() (n int) {
		var h Home
		w.ask("GET", "home", nil, &h)
		for _, x := range h.Needs {
			if x.Kind == "review" {
				n++
			}
		}
		return n
	}
	at := p.passedAt()
	if at.IsZero() || p.asks(at.Add(59*time.Minute)) || !p.asks(at.Add(time.Hour)) {
		t.Errorf("CI passed at %v", at)
	}
	told := func() (n int) {
		var all struct{ Notices []Notice }
		w.ask("GET", "notices", nil, &all)
		for _, x := range all.Notices {
			if x.What == "review" {
				n++
			}
		}
		return n
	}
	w.s.watch.overdue(at.Add(59 * time.Minute))
	if told() != 0 {
		t.Error("the owner is asked before an hour is over")
	}
	w.s.watch.overdue(at.Add(61 * time.Minute))
	w.s.watch.overdue(at.Add(62 * time.Minute))
	if told() != 1 {
		t.Errorf("the owner is told %d times", told())
	}
	w.commented("harbor", 41, p.Commit, "open", "OWNER", M{"text": "wrong", "state": "open"})
	w.stands(harbor, "finding")
	if home() != 1 {
		t.Error("an open finding is not on Home at once")
	}
}

func TestTheRulesAskForItWhileItIsOn(t *testing.T) {
	w := reviewing(t)
	if v := w.fake.Variable("alex/standards", gateVariable); !strings.Contains(v, `"review":true`) || !strings.Contains(v, "alex/harbor") {
		t.Errorf("the reconciler is told %s", v)
	}
	w.must(200, "PUT", "settings/review", M{"on": false}, `"review":false`)
	if v := w.fake.Variable("alex/standards", gateVariable); strings.Contains(v, "review") {
		t.Errorf("the reconciler is told %s", v)
	}
}

func TestWhatCannotBeReadChangesNothing(t *testing.T) {
	w := reviewing(t)
	w.lines("harbor", 41, 200, "src/retry.rs")
	w.stands(harbor, "ready")
	w.fake.Set(func() { w.fake.Broken = true })
	if _, err := w.s.watch.pull(t.Context(), "alex/harbor", 41); err == nil || w.known(harbor).Review != "reviewed" {
		t.Errorf("%v, %+v", err, w.known(harbor))
	}
}

// Two looks at a time come to say it in either order.
func TestWhatIsSaidLastIsWhatIsKnown(t *testing.T) {
	w := reviewing(t)
	w.lines("harbor", 41, 200, "src/retry.rs")
	w.stands(harbor, "ready")
	w.saysOf(w.head(harbor), "Reviewed by fresh agents")
	old := w.known(harbor)
	old.Review = "due"
	w.s.watch.sayReview(t.Context(), &old)
	if got := w.checked(old.Commit); got != "Reviewed by fresh agents" {
		t.Errorf("GitHub was told %q by a look that came late", got)
	}
}

func TestAnAgentReadsThatAReviewDoesNotCount(t *testing.T) {
	c := connected(t, AgentMay{true, true})
	c.fake.Set(func() { c.fake.Said("harbor", 41, c.head(harbor), "due", "OWNER", M{"text": "x", "state": "fixed"}) })
	c.says("standards_open", M{"link": "harbor#41"}, "It does not count")
}

// It hears of no passcode: none is taken from it, and it is not to ask for one.
func TestAnAgentDoesNotTurnItOff(t *testing.T) {
	c := connected(t, AgentMay{true, true})
	c.asApp("write")
	off := M{"link": "/settings", "do": "change", "with": M{"settings": M{"review": false}}}
	c.must(200, "PUT", "settings/review", M{"on": true}, `"review":true`)
	c.refuses("standards_do_lasting", off, "Only the owner can do that, in a browser that is signed in or in an iPhone app")
	if !must(c.s.store.Settings()).Review {
		t.Error("it is off")
	}
}

func TestAReviewOfAnEarlierCommitSaysSo(t *testing.T) {
	const old, now = "1111111111111111111111111111111111111111", "2222222222222222222222222222222222222222"
	r := reviewIn(reviewMark+"\n"+reviewSaid+`{"v":1,"head":"`+now+`","read":"`+old+`","is":"due","summary":"Fine."} -->`, "OWNER")
	if r == nil || r.Commit != old {
		t.Errorf("%+v", r)
	}
}

func TestItIsNotTurnedOnWhereGitHubWouldHoldNothing(t *testing.T) {
	w := signedIn(t)
	w.asApp("read")
	w.must(409, "PUT", "settings/review", M{"on": true}, "may not write checks")
}

func TestTurnedOffItLetsGoOfWhatWaits(t *testing.T) {
	w := reviewing(t)
	w.lines("harbor", 41, 200, "src/retry.rs")
	w.fake.Set(func() { w.fake.Forget("harbor", 41) })
	w.s.watch.poke(harbor)
	w.stands(harbor, "review")
	w.saysOf(w.head(harbor), "waits: Waiting for a review by fresh agents")
	w.must(200, "PUT", "settings/review", M{"on": false}, `"review":false`)
	w.saysOf(w.head(harbor), "No review needed")
}

func TestAnAgentReadsTheReviewAndWhatToLookFor(t *testing.T) {
	c := connected(t, AgentMay{true, true})
	hello := func() string {
		_, out := c.rpc("initialize", M{"protocolVersion": "2025-06-18"})
		return out["result"].(map[string]any)["instructions"].(string)
	}
	if !strings.Contains(hello(), "is better for a review") {
		t.Error("nothing is said of the review while it is off")
	}
	c.asApp("write")
	c.lives()
	c.must(200, "PUT", "settings/review", M{"on": true}, `"review":true`)
	if !strings.Contains(hello(), "asks you to start those agents each time") {
		t.Error("an agent is not told to start them")
	}
	c.lines("harbor", 41, 200, "src/retry.rs")
	c.commented("harbor", 41, c.head(harbor), "open", "OWNER", M{"text": "Retries never stop", "state": "open", "severity": "must", "file": "src/retry.rs"})
	c.stands(harbor, "finding")
	c.says("standards_open", M{"link": "harbor#41"}, "Retries never stop (src/retry.rs)", "`standards review`")
	c.fake.Set(func() {
		for _, part := range []string{"code", "use", "design"} {
			c.fake.File("alex/standards", "agents/review/"+part+".md", "What "+part+" looks for")
		}
	})
	c.says("standards_read", M{"what": "review"}, "What code looks for", "What use looks for", "What design looks for")
}

func TestNobodyLookedAtASmallChange(t *testing.T) {
	w := reviewing(t)
	w.lines("harbor", 41, 5, "a.go")
	for _, is := range []string{"small", "due"} {
		w.fake.Set(func() {
			w.fake.SaidNothing("harbor", 41, w.fake.Pull("alex/harbor", 41)["head"].(M)["sha"].(string), is)
		})
		var page PullPage
		w.ask("GET", "pulls/alex/harbor/41", nil, &page)
		if page.Review != nil || slices.ContainsFunc(page.Talk, func(s Said) bool { return strings.Contains(s.Body, "Review") }) {
			t.Errorf("%s: the page shows %+v", is, page.Review)
		}
	}
}

func TestAnotherBaseIsAnotherChange(t *testing.T) {
	w := reviewing(t, func(w *world) {
		w.lines("harbor", 41, 30, "notes.md")
		w.fake.Set(func() { w.fake.Forget("harbor", 41) })
	})
	w.s.watch.poke(harbor)
	w.saysOf(w.head(harbor), "No review needed")
	w.lines("harbor", 41, 500, "a.py")
	w.s.watch.poke(harbor)
	w.stands(harbor, "review")
}

func TestAWordThatDoesNotReachGitHubIsSaidAgain(t *testing.T) {
	w := signedIn(t)
	w.asApp("write")
	w.s.watch.pause = 50 * time.Millisecond
	w.must(200, "PUT", "settings/review", M{"on": true}, `"review":true`) // (nobody looks by itself here)
	p := w.known(harbor)
	w.s.watch.state.mu.Lock()
	w.s.watch.state.Pulls[harbor].Review = "due"
	w.s.watch.state.mu.Unlock()
	p.Review = "due"
	w.fake.Set(func() { w.fake.Broken = true })
	go func() {
		time.Sleep(120 * time.Millisecond)
		w.fake.Set(func() { w.fake.Broken = false })
	}()
	w.s.watch.sayReview(t.Context(), &p)
	if got := w.checked(p.Commit); got != "waits: Waiting for a review by fresh agents" {
		t.Errorf("GitHub was told %q", got)
	}
	w.s.watch.letIn.Store(harbor+" "+p.Commit, true) // the owner merges it at this moment
	w.s.watch.weighed.Clear()
	n := len(w.fake.ChecksOf(p.Commit))
	w.s.watch.sayReview(t.Context(), &p)
	if len(w.fake.ChecksOf(p.Commit)) != n {
		t.Error("the owner's merge is talked over")
	}
}

func TestWhatIsRememberedIsLetGoOfAndNobodyIsAskedTwice(t *testing.T) {
	w := signedIn(t)
	for i := range 5001 {
		w.s.watch.weighed.Store("said "+itoa(int64(i)), "due0")
	}
	w.s.watch.weighed.Store("asks one", true)
	w.s.watch.overdue(time.Now())
	_, asked := w.s.watch.weighed.Load("asks one")
	if _, said := w.s.watch.weighed.Load("said 7"); said || !asked {
		t.Errorf("said is kept: %v, asked is kept: %v", said, asked)
	}
}
