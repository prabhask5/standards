package main

import (
	"cmp"
	"encoding/json"
	"errors"
	"fmt"
	"html"
	"net/url"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
)

// What each link of the dashboard says to a chat, in words (mcp.go).

// spot is where a link leads: a kind of page, and which one.
type spot struct {
	kind, repo, id string // pull run test repo app machine …; the id is a number, a test, or an app
	asks           url.Values
}

func (p spot) path() string {
	switch p.kind {
	case "home":
		return "/"
	case "pull", "run", "machine":
		return "/" + p.kind + "s/" + p.repo + "/" + p.id
	case "test":
		return "/tests/" + p.repo + "?test=" + url.QueryEscape(p.id)
	case "repo":
		return "/repos/" + p.repo
	case "app":
		return "/apps/" + p.id
	case "person":
		return "/apps/people/" + p.id
	case "mac":
		return "/machines/mac"
	}
	return "/" + p.kind
}

var (
	aNumber    = regexp.MustCompile(`^\d{1,19}$`)
	shortPull  = regexp.MustCompile(`^([\w.-]+(?:/[\w.-]+)?)#(\d+)$`)
	githubPull = regexp.MustCompile(`^/([\w.-]+/[\w.-]+)/(?:pull|issues)/(\d+)(?:/|$)`)
	githubRun  = regexp.MustCompile(`^/([\w.-]+/[\w.-]+)/actions/runs/(\d+)(?:/|$)`)
	githubRepo = regexp.MustCompile(`^/([\w.-]+/[\w.-]+?)(?:\.git)?/?$`)
)

// whole is a repository's name with its owner, however it was written.
func (s *Server) whole(name string) (string, error) {
	found := []string{}
	for _, r := range s.repoList() {
		if strings.EqualFold(r.Name, name) {
			return r.Name, nil
		}
		if strings.EqualFold(short(r.Name), name) {
			found = append(found, r.Name)
		}
	}
	if len(found) > 1 {
		return "", fmt.Errorf("%s may be %s: say it with its owner", name, strings.Join(found, " or "))
	}
	if len(found) == 0 {
		return "", fmt.Errorf("%s is not one of the repositories this dashboard watches: standards_find with what=repos lists them", name)
	}
	return found[0], nil
}

// leads is where a link goes.
func (s *Server) leads(link string) (p spot, err error) {
	link = strings.Trim(strings.TrimSpace(link), "<>")
	no := fmt.Errorf("%q leads to no page of the dashboard. A link of it, a link of GitHub, or short: repo#41, repo, /machines/mac", link)
	in := func(kind, repo, id string) (spot, error) {
		repo, err := s.whole(repo)
		return spot{kind: kind, repo: repo, id: id}, err
	}
	if m := shortPull.FindStringSubmatch(link); m != nil {
		return in("pull", m[1], m[2])
	}
	if link != "" && !strings.HasPrefix(link, "/") && !strings.Contains(link, "://") {
		if strings.Contains(strings.SplitN(link, "/", 2)[0], ".") && strings.Contains(link, "/") {
			link = "https://" + link
		} else if repo, err := s.whole(link); err == nil {
			return spot{kind: "repo", repo: repo}, nil
		} else {
			link = "/" + link
		}
	}
	u, err := url.Parse(link)
	if err != nil || link == "" {
		return p, no
	}
	if h := host(u); h == "github.com" {
		for kind, form := range map[string]*regexp.Regexp{"pull": githubPull, "run": githubRun} {
			if m := form.FindStringSubmatch(u.Path); m != nil {
				return in(kind, m[1], m[2])
			}
		}
		if m := githubRepo.FindStringSubmatch(u.Path); m != nil {
			return in("repo", m[1], "")
		}
		return p, no
	} else if own, _ := url.Parse(s.address); h != "" && h != host(own) {
		return p, fmt.Errorf("%s is neither this dashboard (%s) nor GitHub", h, host(own))
	}
	parts := strings.FieldsFunc(u.Path, func(r rune) bool { return r == '/' })
	parts = append(parts, "", "", "", "")
	p.asks = u.Query()
	switch parts[0] {
	case "", "first":
		p.kind = "home"
	case "pulls", "runs", "machines":
		switch {
		case parts[0] == "machines" && parts[1] == "mac":
			p.kind = "mac"
		case parts[3] != "" && !aNumber.MatchString(parts[3]):
			return p, no
		case parts[3] != "":
			p, err = in(strings.TrimSuffix(parts[0], "s"), parts[1]+"/"+parts[2], parts[3])
		default:
			p.kind = parts[0]
		}
	case "tests":
		if parts[2] != "" {
			p, err = in("test", parts[1]+"/"+parts[2], u.Query().Get("test"))
		} else {
			p.kind = "tests"
		}
	case "repos":
		if parts[2] != "" {
			p, err = in("repo", parts[1]+"/"+parts[2], "")
		} else {
			p.kind = "repos"
		}
	case "apps":
		switch {
		case parts[1] == "people" && parts[2] != "":
			p.kind, p.id = "person", parts[2]
		case slices.Contains([]string{"", "add", "share", "people"}, parts[1]):
			p.kind = "apps"
		default:
			p.kind, p.id = "app", parts[1]
		}
	case "get":
		if p.kind, p.id = "person", parts[1]; p.id == "" {
			return p, no
		}
	case "metrics", "standards", "settings":
		p.kind = parts[0]
	default:
		return p, no
	}
	return p, err
}

func (a *agentAsk) link() (spot, error) { return a.s.leads(a.in.Link) }

// open says all that a link shows.
func (a *agentAsk) open() (string, error) {
	p, err := a.link()
	if err != nil {
		return "", err
	}
	show := map[string]func(spot) (string, error){"home": a.showHome, "pull": a.showPull, "run": a.showRun, "repo": a.showRepo, "test": a.showTest, "app": a.showApp, "person": a.showPerson, "machine": a.showMachine, "mac": a.showMac,
		"pulls": a.lists("pulls"), "runs": a.lists("runs"), "tests": a.lists("tests"), "repos": a.lists("repos"), "machines": a.showMachines, "apps": a.showApps,
		"metrics": a.showMetrics, "standards": a.showStandards, "settings": a.showSettings}[p.kind]
	text, err := show(p)
	if err != nil {
		return "", err
	}
	text = strings.TrimSpace(text)
	if len(text) > inAnswer {
		text = strings.ToValidUTF8(text[:inAnswer], "") + "\n\n(It is longer: standards_read has the log and the changes in parts.)"
	}
	return text + "\n\n" + a.deeds(p), nil
}

// ---- Words -------------------------------------------------------------------------------------------------

func ago(t time.Time) string {
	if t.IsZero() {
		return "never"
	}
	d := time.Since(t)
	switch {
	case d < 0:
		return "in " + long(-d)
	case d < 5*time.Second:
		return "now"
	}
	return long(d) + " ago"
}

func long(d time.Duration) string {
	switch {
	case d < 2*time.Minute:
		return fmt.Sprintf("%d s", int(d.Seconds()))
	case d < 2*time.Hour:
		return fmt.Sprintf("%d min", int(d.Minutes()))
	case d < 48*time.Hour:
		return fmt.Sprintf("%d h %d min", int(d.Hours()), int(d.Minutes())%60)
	}
	return fmt.Sprintf("%d days", int(d.Hours()/24))
}

func inWords(word string) string { return cmp.Or(words.State[word], word) }

// slim is anything as JSON with nothing in it that is empty: what has no form of its own here.
func slim(v any) string {
	raw, _ := json.Marshal(v)
	var x any
	_ = json.Unmarshal(raw, &x)
	var less func(x any) any
	less = func(x any) any {
		switch x := x.(type) {
		case map[string]any:
			for k, v := range x {
				if v = less(v); v == nil || k == "avatar" {
					delete(x, k)
				} else {
					x[k] = v
				}
			}
			if len(x) == 0 {
				return nil
			}
			return x
		case []any:
			out := []any{}
			for _, v := range x {
				if v = less(v); v != nil {
					out = append(out, v)
				}
			}
			if len(out) == 0 {
				return nil
			}
			return out
		case string:
			if x == "" || x == "0001-01-01T00:00:00Z" {
				return nil
			}
		case nil:
			return nil
		}
		return x
	}
	out, _ := json.Marshal(less(x))
	return string(out)
}

var (
	tagPre    = regexp.MustCompile(`(?s)<pre[^>]*>(.*?)</pre>`)
	tagLink   = regexp.MustCompile(`(?s)<a\s[^>]*?href="([^"]*)"[^>]*>(.*?)</a>`)
	tagImage  = regexp.MustCompile(`<img\s[^>]*>`)
	tagHead   = regexp.MustCompile(`<h([1-6])[^>]*>`)
	tagBreak  = regexp.MustCompile(`</?(?:p|div|tr|table|ul|ol|blockquote|details|summary|h[1-6]|br|hr)[^>]*>`)
	tagAny    = regexp.MustCompile(`<[^>]*>`)
	manyLines = regexp.MustCompile(`\n\s*\n\s*`)
)

// plainText is GitHub's HTML as somebody would write it.
func plainText(text string) string {
	text = tagPre.ReplaceAllStringFunc(text, func(m string) string {
		return "\n```\n" + strings.ReplaceAll(strings.Trim(tagAny.ReplaceAllString(tagPre.FindStringSubmatch(m)[1], ""), "\n"), "\n", "\x01") + "\n```\n"
	})
	text = tagImage.ReplaceAllStringFunc(text, func(m string) string {
		says, src := "", ""
		for _, at := range attribute.FindAllStringSubmatch(m, -1) {
			switch at[1] {
			case "alt":
				says = at[2]
			case "src":
				src = at[2]
			}
		}
		return "![" + says + "](" + src + ")"
	})
	text = tagLink.ReplaceAllStringFunc(text, func(m string) string {
		x := tagLink.FindStringSubmatch(m)
		says := strings.TrimSpace(tagAny.ReplaceAllString(x[2], ""))
		if says == "" || says == x[1] || strings.HasPrefix(x[1], "#") {
			return says
		}
		return "[" + says + "](" + x[1] + ")"
	})
	text = tagHead.ReplaceAllString(text, "\n## ")
	text = strings.NewReplacer("<li>", "\n- ", "</td>", " | ", "</th>", " | ", "<strong>", "**", "</strong>", "**", "<code>", "`", "</code>", "`").Replace(text)
	text = tagAny.ReplaceAllString(tagBreak.ReplaceAllString(text, "\n"), "")
	return strings.TrimSpace(strings.ReplaceAll(manyLines.ReplaceAllString(html.UnescapeString(text), "\n\n"), "\x01", "\n"))
}

type sheet struct{ strings.Builder }

func (b *sheet) say(form string, x ...any) { fmt.Fprintf(b, form+"\n", x...) }

func (a *agentAsk) at(path string) string { return a.s.address + path }

func (a *agentAsk) pullLine(p Pull) string {
	out := fmt.Sprintf("- %s#%d %s (%s", short(p.Repo), p.Number, p.Title, inWords(p.State))
	if p.State == "open" {
		out += "; CI " + inWords(p.CI) + "; " + cmp.Or(words.NotYet[p.Merge], inWords(p.Merge))
	} else {
		out += " " + ago(p.Ended)
	}
	return out + ") " + a.at(spot{kind: "pull", repo: p.Repo, id: itoa(int64(p.Number))}.path())
}

func (a *agentAsk) runLine(r Run) string {
	took := ago(r.Created)
	if !r.Ended.IsZero() {
		took = long(r.Ended.Sub(r.Created)) + ", ended " + ago(r.Ended)
	}
	out := fmt.Sprintf("- %s %s: %s, %s, %s", short(r.Repo), cmp.Or(words.Mode[r.Mode], r.Mode), inWords(r.State), r.Title, took)
	if r.Failed > 0 {
		out += fmt.Sprintf(", %d failed", r.Failed)
	}
	return out + " " + a.at(spot{kind: "run", repo: r.Repo, id: itoa(r.ID)}.path())
}

// ---- Pages -------------------------------------------------------------------------------------------------

func (a *agentAsk) showHome(spot) (string, error) {
	var h Home
	if err := a.get("home", &h); err != nil {
		return "", err
	}
	b := &sheet{}
	b.say("# Home\n")
	b.say("## Needs the owner")
	for _, n := range h.Needs {
		link := a.at(n.Link)
		if n.Link == "" {
			link = n.URL
		}
		b.say("- %s: %s. %s %s", cmp.Or(short(n.Repo), "standards"), n.Title, n.Text, link)
	}
	if len(h.Needs) == 0 {
		b.say("Nothing.")
	}
	b.say("\n## Runs now")
	for _, r := range h.Going {
		b.say("%s", a.runLine(r))
	}
	if len(h.Going) == 0 {
		b.say("Nothing.")
	}
	b.say("\n## Repositories")
	for _, r := range h.Repos {
		b.say("%s", a.repoLine(r))
	}
	if h.Deaf != "" {
		b.say("\nGitHub's webhooks do not arrive: %s", h.Deaf)
	}
	return b.String(), nil
}

func (a *agentAsk) repoLine(r Repo) string {
	out := fmt.Sprintf("- %s: main %s", r.Name, cmp.Or(inWords(r.Main), "has no run"))
	if r.Nightly != "" {
		out += ", night " + inWords(r.Nightly)
	}
	if r.Release != nil {
		out += fmt.Sprintf(", release %s with %d commits since", r.Release.Tag, r.Since)
	}
	if r.OpenPulls > 0 {
		out += fmt.Sprintf(", %d open pull requests", r.OpenPulls)
	}
	if r.Pipeline == "none" {
		out += ", not in standards"
	}
	return out + " " + a.at("/repos/"+r.Name)
}

const howToReview = "What is left: in a checkout of it, `standards review` says how many fresh agents to start and what to give each. Go through what they find, then `standards wait` puts it on the pull request. It cannot be merged before that, and only the person can decide otherwise, on the dashboard. Without a shell, standards_read with what=review has what they look for."

func (a *agentAsk) showPull(p spot) (string, error) {
	var x PullPage
	if err := a.get("pulls/"+p.repo+"/"+p.id, &x); err != nil {
		return "", err
	}
	q, b := x.Pull, &sheet{}
	b.say("# %s (%s#%d)\n", q.Title, short(q.Repo), q.Number)
	b.say("%s by %s, %s into %s, at commit %s. %d files, +%d −%d. Opened %s, changed %s.", inWords(q.State), q.Author, q.Branch, q.Base, q.Commit, q.Files, q.Added, q.Removed, ago(q.Created), ago(q.Updated))
	b.say("Here: %s\nGitHub: %s", a.at(p.path()), q.URL)
	if q.State == "open" {
		b.say("CI: %s. Merging: %s. Review by fresh agents: %s.", inWords(q.CI), cmp.Or(words.NotYet[q.Merge], inWords(q.Merge)), map[string]string{"none": "Not asked for", "open": openFindings(q.Findings)}[q.Review]+map[bool]string{true: inWords(q.Review)}[q.Review == "due" || q.Review == "reviewed"])
		if q.Review == "due" || q.Review == "open" {
			b.say("%s", howToReview)
		}
		for _, c := range q.Checks {
			b.say("- %s", slim(c))
		}
	}
	b.say("\n## Description\n\n%s", cmp.Or(plainText(x.Body), "None."))
	if r := x.Review; r != nil {
		b.say("\n## Review by fresh agents (%d, %s), %s\n\n%s\n%s%s", max(1, r.Agents), r.Agent, ago(r.At), r.Summary, r.Did, map[bool]string{false: "\nIt is of an earlier commit, " + r.Commit + "."}[r.Current]+map[bool]string{true: "\nIt does not count: " + r.Why + "."}[r.Current && r.Is == "due" && r.Why != ""])
		for _, f := range r.Findings {
			at := ""
			switch {
			case f.File != "" && f.Line > 0:
				at = fmt.Sprintf(" (%s:%d)", f.File, f.Line)
			case f.File != "":
				at = " (" + f.File + ")"
			}
			b.say("- %s, %s: %s%s %s %s", f.State, cmp.Or(f.Severity, "note"), f.Text, at, f.How, f.Why)
			if f.Picture != "" {
				a.looks(f.Text, f.Picture)
			}
		}
	}
	if x.Run != nil {
		b.say("\n## CI, %s\n", a.at(spot{kind: "run", repo: q.Repo, id: itoa(x.Run.ID)}.path()))
		a.sayRun(b, x.Run)
	}
	if len(x.Talk) > 0 {
		b.say("\n## Conversation")
	}
	for _, t := range x.Talk {
		if t.Kind == "standards" { // (its report of CI, which is above)
			continue
		}
		at := ""
		if t.File != "" {
			at = fmt.Sprintf(" on %s:%d", t.File, t.Line)
		}
		b.say("\n**%s**, %s%s%s, %s\n%s", t.Author, t.Kind, at, map[bool]string{true: " (" + t.State + ")"}[t.State != ""], ago(t.At), plainText(t.Body))
	}
	var files []File
	if err := a.get("pulls/"+p.repo+"/"+p.id+"/files", &files); err == nil {
		b.say("\n## Files (standards_read with what=diff has the changes)")
		for _, f := range files {
			b.say("- %s (%s, +%d −%d)", f.Name, f.State, f.Added, f.Removed)
		}
	}
	var app PullPhone
	if err := a.get("pulls/"+p.repo+"/"+p.id+"/iphone", &app); err == nil && app.App != nil {
		b.say("\n## The iPhone app %s: %s", app.App.Name, app.State)
		if app.Trouble != nil {
			b.say("%s: %s", app.Trouble.Title, app.Trouble.Text)
		}
		if app.Pictures != nil {
			b.say("%d of its %d pictures look different.", app.Pictures.Changed, app.Pictures.Taken)
			for _, st := range app.Pictures.Steps[:min(4, len(app.Pictures.Steps))] {
				if st.Day != nil {
					if st.Day.Before != "" {
						a.looks(st.Name+", before", st.Day.Before)
					}
					a.looks(st.Name+", now", st.Day.Now)
				}
			}
		}
	}
	return b.String(), nil
}

func (a *agentAsk) sayFailures(b *sheet, d *Detail) {
	for _, u := range d.Unplanned {
		b.say("✗ Nothing of it ran: %s", u)
	}
	for i, f := range d.Failures {
		b.say("\n✗ %d. %s (%s)", i+1, f.Name, f.Suite)
		if f.File != "" {
			b.say("  %s:%d", f.File, f.Line)
		}
		if f.Message != "" {
			b.say("  %s", f.Message)
		}
		if out := strings.TrimSpace(f.Output); out != "" && out != strings.TrimSpace(f.Message) {
			lines := strings.Split(out, "\n")
			b.say("```\n%s\n```", strings.Join(lines[max(0, len(lines)-40):], "\n"))
		}
		if f.Command != "" {
			b.say("  alone: %s", f.Command)
		}
	}
	for _, st := range d.Broken {
		b.say("! %s did not finish, which is standards' and not the change's: %s", st.Name, st.Error)
	}
	for _, f := range d.Flakes {
		b.say("~ %s (%s) failed once and then passed", f.Name, f.Suite)
	}
}

func (a *agentAsk) sayRun(b *sheet, d *Detail) {
	b.say("%s. Began %s.", inWords(d.State), ago(d.Created))
	a.sayFailures(b, d)
	b.say("\nJobs:")
	for _, j := range d.Jobs {
		took := ""
		switch {
		case !j.Ended.IsZero():
			took = ", " + long(j.Ended.Sub(j.Started))
		case !j.Started.IsZero():
			took = ", for " + long(time.Since(j.Started))
		case !j.Queued.IsZero():
			took = ", waits for a machine since " + ago(j.Queued)
		}
		b.say("- %s: %s%s (job %d)", last(j.Name), inWords(j.State), took, j.ID)
	}
}

func (a *agentAsk) showRun(p spot) (string, error) {
	var d Detail
	if err := a.get("runs/"+p.repo+"/"+p.id, &d); err != nil {
		return "", err
	}
	b := &sheet{}
	b.say("# %s: %s\n", short(d.Repo), d.Title)
	b.say("%s of %s at %s (%s), attempt %d.", cmp.Or(words.Mode[d.Mode], d.Mode), d.Branch, d.Commit, d.Event, d.Attempt)
	b.say("Here: %s\nGitHub: %s", a.at(p.path()), d.URL)
	if d.Pull > 0 {
		b.say("Pull request: %s", a.at(spot{kind: "pull", repo: d.Repo, id: itoa(int64(d.Pull))}.path()))
	}
	a.sayRun(b, &d)
	if d.Ended.IsZero() {
		var live json.RawMessage
		if a.get("runs/"+p.repo+"/"+p.id+"/live", &live) == nil {
			b.say("\nWhat its jobs say now: %s", shorten(slim(live), 4000))
		}
	}
	return b.String(), nil
}

func shorten(text string, most int) string {
	if len(text) > most {
		return strings.ToValidUTF8(text[:most], "") + " …"
	}
	return text
}

func (a *agentAsk) showRepo(p spot) (string, error) {
	at := slices.IndexFunc(a.s.repoList(), func(r Repo) bool { return r.Name == p.repo })
	if at < 0 {
		return "", errNotThere
	}
	r, b := a.s.repoList()[at], &sheet{}
	b.say("# %s\n", r.Name)
	b.say("%s\n", a.repoLine(r))
	r.Hands, r.Standard = nil, slices.DeleteFunc(slices.Clone(r.Standard), func(x Asked) bool { return x.OK })
	b.say("%s\n", slim(r))
	if len(r.Standard) == 0 {
		b.say("Everything the standard asks of it is as it should be.")
	}
	var runs Runs
	if a.get("runs?most=8&repo="+url.QueryEscape(p.repo), &runs) == nil {
		b.say("\nLast runs:")
		for _, x := range runs.Runs {
			b.say("%s", a.runLine(x))
		}
	}
	return b.String(), nil
}

func (a *agentAsk) showTest(p spot) (string, error) {
	var t TestLine
	if err := a.get("tests/"+p.repo+"?test="+url.QueryEscape(p.id), &t); err != nil {
		return "", err
	}
	return fmt.Sprintf("# %s\n\n%s\n\n%s", t.Name, a.testLine(t), slim(t.Trail)), nil
}

func (a *agentAsk) testLine(t TestLine) string {
	out := fmt.Sprintf("- %s %s::%s: %d runs, %d failures, %d flakes, the last %d clean, %.1f s", short(t.Repo), t.Suite, t.ID, t.Runs, t.Failures, t.Flakes, t.Clean, t.Seconds)
	if t.Held != nil {
		out += ", in quarantine"
	}
	return out + " " + a.at(spot{kind: "test", repo: t.Repo, id: t.Suite + "::" + t.ID}.path())
}

func (a *agentAsk) showApps(spot) (string, error) {
	var x Phones
	if err := a.get("iphone", &x); err != nil {
		return "", err
	}
	b := &sheet{}
	b.say("# iPhone apps\n")
	if x.Trouble != nil {
		b.say("**%s.** %s %s\n", x.Trouble.Title, x.Trouble.Text, x.Trouble.Link)
	}
	for _, p := range x.Phones {
		b.say("- iPhone: %s, %s", p.Name, slim(p))
	}
	for _, p := range x.Apps {
		b.say("%s", a.appLine(p))
	}
	if len(x.Apps) == 0 {
		b.say("No repository has an app yet. standards_read with what=\"skill standards-repository\" says how one begins.")
	} else {
		b.say("\n## Shared with other people\n\n%s", x.shared())
	}
	return b.String(), nil
}

func (a *agentAsk) appLine(p PhoneApp) string {
	out := "- " + p.Name + " (" + p.ID + ", " + short(p.Repo) + "): "
	if p.Newest != nil {
		out += "version " + p.Newest.Version + ", opens until " + p.Newest.Ends
	} else {
		out += "no version yet"
	}
	if p.Making != nil {
		out += ", " + p.Making.State
	}
	if p.Trouble != nil {
		out += ", " + p.Trouble.Title
	}
	return out + " " + a.at("/apps/"+p.ID)
}

func (a *agentAsk) app(id string) (PhoneApp, error) {
	var x Phones
	if err := a.get("iphone", &x); err != nil {
		return PhoneApp{}, err
	}
	for _, p := range x.Apps {
		if strings.EqualFold(p.ID, id) || strings.EqualFold(p.Name, id) {
			return p, nil
		}
	}
	return PhoneApp{}, fmt.Errorf("there is no app %s: /apps lists them", id)
}

func (a *agentAsk) showApp(p spot) (string, error) {
	x, err := a.app(p.id)
	if err != nil {
		return "", err
	}
	return "# " + x.Name + "\n\n" + a.appLine(x) + "\n\n" + slim(x), nil
}

func (a *agentAsk) showMachines(spot) (string, error) {
	var x json.RawMessage
	if err := a.get("machines", &x); err != nil {
		return "", err
	}
	return "# Machines\n\n`room`: whether one is free now. `going`: those that are there. `line`: who waits.\n\n" + slim(x), nil
}

func (a *agentAsk) showMachine(p spot) (string, error) {
	var x MachinePage
	if err := a.get("machines/"+p.repo+"/"+p.id, &x); err != nil {
		return "", err
	}
	b := &sheet{}
	b.say("# Machine of %s\n\n%s since %s, %s. %s %s", short(x.Repo), x.State, ago(x.Since), x.System, x.What, x.Why)
	for i, c := range x.All {
		b.say("- command %d: `%s`: %s, code %d, %.0f s %s", c.Number, shorten(c.Run, 300), c.State, c.Code, c.Seconds, c.Says)
		if i == 0 {
			var out Printed
			if a.get(fmt.Sprintf("machines/%s/%s/commands/%d", p.repo, p.id, c.Number), &out) == nil {
				lines := strings.Split(strings.TrimSpace(out.Text), "\n")
				b.say("```\n%s\n```", strings.Join(lines[max(0, len(lines)-60):], "\n"))
			}
		}
	}
	for _, k := range x.Kept {
		b.say("- kept: %s", slim(k))
	}
	for _, s := range x.Pictures[:min(6, len(x.Pictures))] {
		a.looks(s.Path, s.Src)
	}
	return b.String(), nil
}

func (a *agentAsk) showMac(spot) (string, error) {
	var x MacPage
	if err := a.get("mac", &x); err != nil {
		return "", err
	}
	for _, p := range x.Phones {
		a.looks("The iPhone of "+p.Repo, "/api/v1/mac/phones/"+p.Repo+"/"+itoa(p.Run)+"/picture")
	}
	return "# The owner's Mac\n\n" + slim(x), nil
}

func (a *agentAsk) showMetrics(p spot) (string, error) {
	var x json.RawMessage
	q := url.Values{}
	for _, k := range []string{"repo", "days"} {
		if v := p.asks.Get(k); v != "" {
			q.Set(k, v)
		}
	}
	if err := a.get("metrics?"+q.Encode(), &x); err != nil {
		return "", err
	}
	return "# Metrics\n\nOf every repository unless the link has ?repo=owner/name; ?days=7, 30 or 84.\n\n" + slim(x), nil
}

func (a *agentAsk) showStandards(spot) (string, error) {
	var x json.RawMessage
	if err := a.get("standards", &x); err != nil {
		return "", err
	}
	return "# standards itself\n\n`channel`: the tag every repository calls, and the commits it can be moved to. `incidents`: runs it held up.\n\n" + slim(x), nil
}

func (a *agentAsk) showSettings(spot) (string, error) {
	b := &sheet{}
	b.say("# Settings\n")
	for _, x := range []struct{ name, path string }{{"This dashboard", "settings"}, {"What the repositories are held to", "standard"}, {"GitHub's webhooks", "settings/hooks"}, {"Other services with machines", "sources"}} {
		var v json.RawMessage
		if err := a.get(x.path, &v); err != nil {
			b.say("## %s\n%s\n", x.name, err)
			continue
		}
		b.say("## %s\n%s\n", x.name, slim(v))
	}
	b.say("## Done lately")
	text, err := a.log(20)
	b.say("%s", text)
	return b.String(), err
}

func (a *agentAsk) log(most int) (string, error) {
	var log []Entry
	if err := a.get("audit", &log); err != nil {
		return "", err
	}
	b := &sheet{}
	for _, e := range log[:min(most, len(log))] {
		b.say("- %s: %s %s%s%s", ago(e.At), e.Action, e.Target, map[bool]string{true: ", by " + e.By}[e.By != ""], map[bool]string{true: ", refused: " + e.Error}[e.Error != ""])
	}
	return b.String(), nil
}

// ---- Lists -------------------------------------------------------------------------------------------------

var finds = []string{"pulls", "past", "runs", "tests", "repos", "machines", "apps", "done"}

func (a *agentAsk) lists(what string) func(spot) (string, error) {
	return func(p spot) (string, error) {
		a.in.What = what
		a.in.Repo, a.in.State, a.in.Find = cmp.Or(a.in.Repo, p.asks.Get("repo")), cmp.Or(a.in.State, p.asks.Get("state")), cmp.Or(a.in.Find, p.asks.Get("find"))
		return a.find()
	}
}

func (a *agentAsk) find() (string, error) {
	in, most := &a.in, min(max(a.in.Most, 0), 200)
	if most == 0 {
		most = 20
	}
	q := url.Values{"most": {"200"}}
	if in.Repo != "" {
		repo, err := a.s.whole(in.Repo)
		if err != nil {
			return "", err
		}
		q.Set("repo", repo)
	}
	if in.State != "" {
		q.Set("state", in.State)
	}
	has := func(text string) bool {
		for _, w := range strings.Fields(strings.ToLower(in.Find)) {
			if !strings.Contains(strings.ToLower(text), w) {
				return false
			}
		}
		return true
	}
	lines, total := []string{}, 0
	adds := func(text string) {
		if has(text) {
			if total++; len(lines) < most {
				lines = append(lines, text)
			}
		}
	}
	switch in.What {
	case "pulls", "past":
		pulls := []Pull{}
		if in.What == "pulls" {
			if err := a.get("pulls", &pulls); err != nil {
				return "", err
			}
		} else {
			q.Set("most", "5000")
			var past PastPulls
			if err := a.get("pulls/past?"+q.Encode(), &past); err != nil {
				return "", err
			}
			pulls = past.Pulls
		}
		for _, p := range pulls {
			if q.Get("repo") == "" || p.Repo == q.Get("repo") {
				adds(a.pullLine(p))
			}
		}
	case "runs":
		q.Set("most", "5000")
		var runs Runs
		if err := a.get("runs?"+q.Encode(), &runs); err != nil {
			return "", err
		}
		for _, r := range runs.Runs {
			adds(a.runLine(r))
		}
	case "tests":
		if in.Find != "" {
			q.Set("find", in.Find)
			in.Find = ""
		}
		var t TestPage
		if err := a.get("tests?"+q.Encode(), &t); err != nil {
			return "", err
		}
		for _, x := range t.Tests {
			adds(a.testLine(x))
		}
		total = t.Total
	case "repos":
		for _, r := range a.s.repoList() {
			adds(a.repoLine(r))
		}
	case "machines":
		return a.showMachines(spot{})
	case "apps":
		return a.showApps(spot{})
	case "done":
		return a.log(most)
	default:
		return "", errors.New("what: one of " + strings.Join(finds, ", "))
	}
	if len(lines) == 0 {
		return "Nothing.", nil
	}
	return fmt.Sprintf("%d of %d:\n%s", len(lines), total, strings.Join(lines, "\n")), nil
}

// ---- What is long ------------------------------------------------------------------------------------------

func (a *agentAsk) read() (string, error) {
	what, of, _ := strings.Cut(strings.TrimSpace(a.in.What), " ")
	of = strings.TrimSpace(of)
	switch what {
	case "rules":
		text, err := a.s.kitFile(a.ctx, "agents/RULES.md")
		return part(text, a.in.From, "The rules"), err
	case "review":
		all := []string{}
		for _, of := range []string{"code", "use", "design"} {
			text, err := a.s.kitFile(a.ctx, "agents/review/"+of+".md")
			if err != nil {
				return "", err
			}
			all = append(all, text)
		}
		return part(strings.Join(all, "\n"), a.in.From, "What reviewers look for"), nil
	case "skill", "doc":
		path := map[string]string{"skill": "agents/skills/" + of + "/SKILL.md", "doc": "docs/" + strings.TrimSuffix(of, ".md") + ".md"}[what]
		if !regexp.MustCompile(`^[\w.-]+$`).MatchString(of) || strings.Contains(of, "..") {
			return "", errors.New("which " + what + "? Its name alone")
		}
		text, err := a.s.kitFile(a.ctx, path)
		if missing(err) {
			return "", fmt.Errorf("standards has no %s %s", what, of)
		}
		return part(text, a.in.From, of), err
	}
	p, err := a.link()
	if err != nil {
		return "", err
	}
	switch {
	case what == "log" && p.kind == "run":
		var d Detail
		if err := a.get("runs/"+p.repo+"/"+p.id, &d); err != nil {
			return "", err
		}
		at := slices.IndexFunc(d.Jobs, func(j Job) bool { return itoa(j.ID) == of || last(j.Name) == of || j.Name == of })
		if at < 0 {
			names := []string{}
			for _, j := range d.Jobs {
				names = append(names, last(j.Name))
			}
			return "", errors.New("which job? " + strings.Join(names, ", "))
		}
		var log Log
		if err := a.get(fmt.Sprintf("runs/%s/%s/jobs/%d/log", p.repo, p.id, d.Jobs[at].ID), &log); err != nil {
			return "", err
		}
		if a.in.From == 0 { // where it failed is at its end
			a.in.From = max(1, strings.Count(log.Text, "\n")-400)
		}
		return part(log.Text, a.in.From, "The log"), nil
	case what == "diff" && p.kind == "pull":
		var files []File
		if err := a.get("pulls/"+p.repo+"/"+p.id+"/files", &files); err != nil {
			return "", err
		}
		b := &sheet{}
		for _, f := range files {
			if of == "" || f.Name == of || f.Before == of {
				b.say("--- %s (%s)\n%s\n", f.Name, f.State, cmp.Or(f.Patch, "(no text, or too large for GitHub to show)"))
			}
		}
		if b.Len() == 0 {
			return "", errors.New("it changes no file " + of)
		}
		return part(b.String(), a.in.From, "The change"), nil
	case what == "output" && p.kind == "machine":
		n, err := strconv.Atoi(of)
		if err != nil {
			return "", errors.New("which command? Its number")
		}
		var out Printed
		if err := a.get(fmt.Sprintf("machines/%s/%s/commands/%d", p.repo, p.id, n), &out); err != nil {
			return "", err
		}
		return part(out.Text, a.in.From, "The output"), nil
	}
	return "", errors.New("what: log JOB of a run, diff of a pull request, output N of a machine, rules, skill NAME or doc NAME")
}

// ---- Waiting -----------------------------------------------------------------------------------------------

// wait looks until something is through or a failure is known, and says every time what it waits for.
func (a *agentAsk) wait() (string, error) {
	p, err := a.link()
	if err != nil {
		return "", err
	}
	most := time.Duration(min(max(cmp.Or(a.in.Seconds, oneWait), 1), oneWait)) * time.Second
	until, first := time.Now().Add(most), ""
	for n := 0; ; n++ {
		now, over, err := a.stands(p)
		if err != nil {
			return "", err
		}
		if n == 0 {
			first = now
		}
		switch {
		case over:
			return "Through.\n" + now, nil
		case now != first:
			return "New, and not through yet: call standards_wait again to go on.\n" + now, nil
		case !time.Now().Before(until):
			return "Not through yet: call standards_wait again to go on, and tell the person what you wait for.\n" + now, nil
		}
		select {
		case <-a.ctx.Done():
			return "", a.ctx.Err()
		case <-time.After(min(2*time.Second, max(10*time.Millisecond, time.Until(until)))):
		}
	}
}

// stands is how something is now, in words that change only when it does, and whether it is through.
func (a *agentAsk) stands(p spot) (now string, over bool, err error) {
	b := &sheet{}
	switch p.kind {
	case "pull", "run":
		var d *Detail
		if p.kind == "pull" {
			var x PullPage
			if err := a.get("pulls/"+p.repo+"/"+p.id, &x); err != nil {
				return "", false, err
			}
			if d = x.Run; d == nil {
				return "Its newest commit has no CI run yet.", x.Pull.State != "open", nil
			}
		} else if err := a.get("runs/"+p.repo+"/"+p.id, &d); err != nil {
			return "", false, err
		}
		b.say("%s: %s, since %s. %s", d.Title, inWords(d.State), d.Created.UTC().Format("15:04 UTC"), a.at(spot{kind: "run", repo: d.Repo, id: itoa(d.ID)}.path()))
		done, waits, works := 0, []string{}, []string{}
		for _, j := range d.Jobs {
			switch {
			case !j.Ended.IsZero():
				done++
			case j.Started.IsZero():
				waits = append(waits, last(j.Name))
			default:
				works = append(works, last(j.Name)+" (since "+j.Started.UTC().Format("15:04")+")")
			}
		}
		b.say("%d of %d jobs are done.", done, len(d.Jobs))
		if len(works) > 0 {
			b.say("At work: %s", strings.Join(works, ", "))
		}
		if len(waits) > 0 {
			b.say("Waits for a machine: %s", strings.Join(waits, ", "))
		}
		a.sayFailures(b, d)
		return b.String(), !d.Ended.IsZero(), nil
	case "machine":
		var x MachinePage
		if err := a.get("machines/"+p.repo+"/"+p.id, &x); err != nil {
			return "", false, err
		}
		b.say("The machine: %s since %s. %s %s", x.State, x.Since.UTC().Format("15:04 UTC"), x.What, x.Why)
		busy := slices.Contains([]string{"queued", "waits", "preparing", "waking"}, x.State)
		for _, c := range x.All {
			if c.Port == 0 && (c.State == "waits" || c.State == "runs") {
				busy = true
			}
			b.say("- command %d: %s, code %d %s", c.Number, c.State, c.Code, c.Says)
		}
		return b.String(), !busy || x.State == "ended", nil
	case "app":
		x, err := a.app(p.id)
		if err != nil {
			return "", false, err
		}
		b.say("%s", a.appLine(x))
		busy := x.Making != nil && x.Trouble == nil
		if x.Making != nil {
			b.say("%s, step %d of %d", x.Making.State, x.Making.Step, x.Making.Of)
		}
		for _, v := range x.Previews {
			if v.Making != nil {
				busy = busy || v.Trouble == nil
				b.say("- its pull request %d: %s, step %d of %d", v.Pull, v.Making.State, v.Making.Step, v.Making.Of)
			}
		}
		return b.String(), !busy, nil
	}
	return "", false, errors.New("there is nothing to wait for at this link: a run, a pull request, a machine or an app")
}
