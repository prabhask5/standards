package main

import (
	"io"
	"slices"
	"strings"
	"testing"
)

const (
	theirs = "https://github.com/"
	ours   = "https://ci.example.com"
)

// described is what the API answers for a pull request's description that GitHub renders as this.
func (w *world) described(html string) string {
	w.t.Helper()
	w.fake.Set(func() { w.fake.Pull("alex/atlas", 212)["body_html"] = html })
	w.s.gh.reconnect() // nothing is used again
	var p PullPage
	w.ask("GET", "pulls/alex/atlas/212", nil, &p)
	return p.Body
}

func TestALinkToWhatTheDashboardHasLeadsThere(t *testing.T) {
	w := signedIn(t)
	run := itoa(w.s.watch.runsOf("alex/atlas")[0].ID)
	for from, to := range map[string]string{
		"alex/atlas/pull/213":            "/pulls/alex/atlas/213",  // open
		"alex/harbor/pull/40":            "/pulls/alex/harbor/40",  // merged, of another repository
		"alex/atlas/pull/207/":           "/pulls/alex/atlas/207",  // closed
		"alex/lantern/issues/87":         "/pulls/alex/lantern/87", // GitHub takes this for a pull request too
		"Alex/Atlas/pull/213":            "/pulls/alex/atlas/213",
		"alex/atlas":                     "/repos/alex/atlas",
		"alex/recipes":                   "/repos/alex/recipes", // without standards: it has a page all the same
		"alex/atlas/actions/runs/" + run: "/runs/alex/atlas/" + run,
		"alex/atlas/actions/runs/" + run + "/job/77?pr=212": "/runs/alex/atlas/" + run,
	} {
		got := w.described(`<p>See <a class="x" title="a > b" href="` + theirs + from + `" data-url="` + theirs + from + `">this</a>.</p>`)
		if want := `<p>See <a class="x" title="a > b" href="` + ours + to + `" data-url="` + theirs + from + `">this</a>.</p>`; got != want {
			t.Errorf("%s became\n%s\nnot\n%s", from, got, want)
		}
	}
	if got, want := w.described(`<a href="https://www.github.com/alex/atlas/pull/213">x</a>`), `<a href="`+ours+`/pulls/alex/atlas/213">x</a>`; got != want {
		t.Errorf("GitHub's other name: %s", got)
	}
}

func TestALinkToWhatTheDashboardDoesNotHaveStaysGitHubs(t *testing.T) {
	w := signedIn(t)
	run := itoa(w.s.watch.runsOf("alex/atlas")[0].ID)
	for _, to := range []string{
		theirs + "alex/lantern/issues/88",                             // an issue
		theirs + "alex/atlas/pull/9999",                               // none it knows
		theirs + "alex/atlas/actions/runs/1",                          // too old, or not of ci.yml
		theirs + "alex/lantern/actions/runs/" + run,                   // another repository's
		theirs + "alex/atlas/actions/runs/" + run + "/attempts/1",     // only the last one is shown
		theirs + "alex/atlas/actions/runs/" + run + "/job/7#step:4:2", // a line of a log
		theirs + "alex/atlas/pull/213/files",
		theirs + "alex/atlas/pull/213#issuecomment-1",
		theirs + "alex/atlas/pull/213?diff=split",
		theirs + "alex/atlas/commit/0123456789012345678901234567890123456789",
		theirs + "alex/atlas/blob/main/README.md",
		theirs + "alex/atlas/releases/213",
		theirs + "alex/atlas#install",
		theirs + "alex",
		theirs + "alex/atlas/pull/99999999999999999999",
		theirs + "someone/else/pull/213",
		"https://example.com/alex/atlas/pull/213",
		"https://github.com.example.com/alex/atlas/pull/213",
		"/alex/atlas/pull/213",
		"#user-content-fn-1",
		"https://%zz/",
		"",
	} {
		html := `<a href="` + to + `">` + to + `</a>`
		if got := w.described(html); got != html {
			t.Errorf("%q became %s", to, got)
		}
	}
}

func TestAJobOfARunThatWasStartedAgainStaysGitHubs(t *testing.T) {
	w := signedIn(t)
	run := w.s.watch.runsOf("alex/atlas")[0]
	job, all := theirs+"alex/atlas/actions/runs/"+itoa(run.ID)+"/job/7", theirs+"alex/atlas/actions/runs/"+itoa(run.ID)
	w.s.watch.state.mu.Lock()
	w.s.watch.state.Runs["alex/atlas"][0].Attempt = 2
	w.s.watch.state.mu.Unlock()
	got := w.described(`<a href="` + job + `">job</a><a href="` + all + `">run</a>`)
	if want := `<a href="` + job + `">job</a><a href="` + ours + "/runs/alex/atlas/" + itoa(run.ID) + `">run</a>`; got != want {
		t.Errorf("%s, not %s", got, want)
	}
}

func TestOnlyLinksAreChanged(t *testing.T) {
	w := signedIn(t)
	at := theirs + "alex/atlas/pull/213"
	for from, to := range map[string]string{
		// An address somebody pasted is shown as where it leads.
		`<a href="` + at + `">` + at + `</a>`: `<a href="` + ours + `/pulls/alex/atlas/213">` + ours + `/pulls/alex/atlas/213</a>`,
		// What is only text, a picture, or another attribute stays, also inside a link that changes.
		`<p>` + at + ` <code>&lt;a href="` + at + `"&gt;</code><img src="` + at + `"></p>`: `<p>` + at + ` <code>&lt;a href="` + at + `"&gt;</code><img src="` + at + `"></p>`,
		`<a title="x href=" name="n">y</a><a href="` + at + `"><img alt="` + at + `"></a>`: `<a title="x href=" name="n">y</a><a href="` + ours + `/pulls/alex/atlas/213"><img alt="` + at + `"></a>`,
		``: ``,
	} {
		if got := w.described(from); got != to {
			t.Errorf("%s became\n%s", from, got)
		}
	}
}

func TestStandardsReportLeadsToItsRun(t *testing.T) {
	w := signedIn(t)
	var p PullPage
	w.ask("GET", "pulls/alex/atlas/212", nil, &p)
	report := p.Talk[slices.IndexFunc(p.Talk, func(s Said) bool { return s.Kind == "standards" })]
	if want := `<a href="` + ours + "/runs/alex/atlas/" + itoa(p.Run.ID) + `">run</a>`; !strings.Contains(report.Body, want) || !strings.Contains(report.Body, theirs+"alex/atlas/commit/") {
		t.Errorf("the report is %s, without %s or its commit", report.Body, want)
	}
	if !strings.HasPrefix(report.URL, theirs) {
		t.Errorf("the way to the comment on GitHub is %s", report.URL)
	}
}

func TestATextSaysWhichOfItsPullRequestsAreHere(t *testing.T) {
	w := signedIn(t)
	for text, want := range map[string][]int{
		"Tiles are read once (#210)":                   {210},
		`Revert "Tiles (#210)" (#213), and #210 again`: {210, 213},
		"#207: closed":                           {207},
		"harbor#40, alex/atlas#210 and page#210": nil, // another repository's, or none
		"#9999 #210x &#210;":                     nil,
		"":                                       nil,
	} {
		if got := w.s.watch.named("alex/atlas", text); !slices.Equal(got, want) {
			t.Errorf("%q names %v, not %v", text, got, want)
		}
	}

	main := w.s.watch.runsOf("alex/atlas")
	at := slices.IndexFunc(main, func(r Run) bool { return r.Title == "Tiles are read once (#210)" })
	var d Detail
	w.ask("GET", "runs/alex/atlas/"+itoa(main[at].ID), nil, &d)
	if !slices.Equal(d.Pulls, []int{210}) {
		t.Errorf("a run's title names %v", d.Pulls)
	}
	if got := w.repo("alex/atlas").Standard[3].Pulls; !slices.Equal(got, []int{210}) {
		t.Errorf("the checklist names %v", got)
	}
	w.s.watch.state.mu.RLock()
	kept := w.s.watch.state.Repos["alex/atlas"].Standard[3].Pulls
	w.s.watch.state.mu.RUnlock()
	if kept != nil {
		t.Errorf("an answer was written into what is kept: %v", kept)
	}
	w.fake.Set(func() { w.fake.Pull("alex/atlas", 212)["title"] = "Goes on where #210 ended" })
	w.s.gh.reconnect() // nothing is used again
	var p PullPage
	w.ask("GET", "pulls/alex/atlas/212", nil, &p)
	if !slices.Equal(p.Pulls, []int{210}) {
		t.Errorf("a pull request's title names %v", p.Pulls)
	}
}

func TestACommitOfStandardsKnowsItsPullRequest(t *testing.T) {
	w := signedIn(t)
	var page Standing
	w.ask("GET", "standards", nil, &page)
	got := []int{}
	for _, c := range page.Channel.Past {
		got = append(got, c.Pull)
	}
	if want := []int{0, 0, 12, 0}; !slices.Equal(got, want) {
		t.Errorf("the commits are of %v, not %v", got, want)
	}
	for title, want := range map[string]int{"What #12 broke": 0, "It works (#12) again": 0, "Never seen (#13)": 0, `Revert "x (#13)" (#12)`: 12} {
		if got := w.s.watch.madeOf("alex/standards", title); got != want {
			t.Errorf("%q is of %d, not %d", title, got, want)
		}
	}
}

func TestAPictureOfAPrivateRepositoryIsFetchedForItsReader(t *testing.T) {
	w := signedIn(t)
	sha := strings.Repeat("a1", 20)
	at := func(repo, name string) string {
		return theirs + "alex/" + repo + "/blob/" + sha + "/" + name + "?raw=true"
	}
	show := func(src string) string {
		return `<a href="` + at("recipes", "x.png") + `"><img width="160" src="` + src + `" alt="a > b"></a>`
	}
	mine := ours + "/api/v1/pictures/alex/recipes/" + sha + "/"
	for from, to := range map[string]string{
		at("recipes", "home/phone-day-webkit.png"):     mine + "home/phone-day-webkit.png",
		at("recipes", "a%20list%20%28long%29/b.png"):   mine + "a%20list%20%28long%29/b.png",
		at("atlas", "home/phone-day-webkit.png"):       "", // public: everybody can load it
		at("strangers", "home/phone-day-webkit.png"):   "",
		theirs + "alex/recipes/blob/main/x.png":        "", // a branch: not what was shown then
		"https://example.com/alex/recipes/blob/" + sha: "",
	} {
		if to == "" {
			to = from
		}
		if got := w.described(show(from)); got != show(to) {
			t.Errorf("%s became\n%s", from, got)
		}
	}
	w.fake.Set(func() { w.fake.File("alex/recipes", "a list (long)/b.png", "\x89PNG its bytes") })
	res := w.fetch("pictures/alex/recipes/" + sha + "/a%20list%20%28long%29/b.png")
	if res.status != 200 || res.kind != "image/png" || res.body != "\x89PNG its bytes" || !strings.HasPrefix(res.cache, "private,") {
		t.Errorf("the picture is %+v", res)
	}
	for _, no := range []string{"alex/recipes/" + sha + "/gone.png", "alex/recipes/" + sha + "/%2e%2e%2f%2e%2e%2fatlas%2fb.png", "alex/recipes/" + sha + "/page.svg", "alex/recipes/main/b.png", "alex/strangers/" + sha + "/b.png"} {
		if res := w.fetch("pictures/" + no); res.status != 404 {
			t.Errorf("%s: %+v", no, res)
		}
	}
	w.must(200, "DELETE", "/auth/session", nil, "false")
	if res := w.fetch("pictures/alex/recipes/" + sha + "/a%20list%20%28long%29/b.png"); res.status != 401 {
		t.Errorf("signed out: %+v", res)
	}
}

type fetched struct {
	status            int
	kind, cache, body string
}

func (w *world) fetch(path string) fetched {
	w.t.Helper()
	res, err := w.c.Get(w.web.URL + "/api/v1/" + path)
	if err != nil {
		w.t.Fatal(err)
	}
	defer res.Body.Close()
	data, _ := io.ReadAll(res.Body)
	return fetched{res.StatusCode, res.Header.Get("Content-Type"), res.Header.Get("Cache-Control"), string(data)}
}
