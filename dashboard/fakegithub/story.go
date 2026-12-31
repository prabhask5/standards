package fakegithub

import (
	"encoding/json"
	"fmt"
	"math"
	"math/rand/v2"
	"slices"
	"strings"
	"time"
)

type suite struct {
	name  string
	tier  int
	secs  float64
	tests []string
	night []string // only at night, on each of these systems
}

var suites = map[string][]suite{
	"atlas": {
		{"static", 0, 34, []string{"cargo fmt", "cargo clippy", "no leftovers", "no secrets"}, nil},
		{"unit", 1, 96, []string{"route::finds_the_shortest_way", "route::a_closed_road_is_avoided", "tiles::a_tile_is_read_once", "tiles::the_cache_gives_up_the_oldest", "import::keeps_the_order", "import::a_broken_file_is_named"}, nil},
		{"image", 2, 141, []string{"it starts with nothing configured", "GET /health", "GET /tiles/0/0/0"}, nil},
		{"e2e", 2, 260, []string{"search > finds a street", "search > says when nothing is found", "map > zooms where the pointer is", "map > keeps its place after a reload"}, nil},
		{"fuzz", 3, 600, []string{"tile_decode", "import"}, nil},
		{"restore", 3, 540, []string{"old: a server is built", "new: it is rebuilt", "new: reboots and comes back", "new: everything is as it was"}, []string{"ubuntu", "fedora", "arch"}},
	},
	"lantern": {
		{"static", 0, 21, []string{"prettier", "eslint", "tsc", "no leftovers"}, nil},
		{"unit", 1, 18, []string{"lists sort by date", "a draft is kept offline", "times are in the reader's zone"}, nil},
		{"e2e", 2, 188, []string{"sign in > a wrong passcode says so", "reading > the place is kept", "reading > goes on offline"}, nil},
	},
	"harbor": {
		{"static", 0, 12, []string{"gofmt", "go vet"}, nil},
		{"unit", 1, 25, []string{"TestQueueKeepsOrder", "TestRetryBacksOff", "TestStopWaitsForWork"}, nil},
	},
}

const message = `assertion failed: the rows come back in the order they were given
  left:  ["Harbour Street", "Mill Lane", "Abbey Road"]
 right: ["Abbey Road", "Harbour Street", "Mill Lane"]`

const patch = `@@ -41,9 +41,12 @@ impl Import {
     pub fn read(&mut self, rows: impl Iterator<Item = Row>) -> Result<Vec<Row>> {
-        let mut out = Vec::new();
-        for row in rows {
-            out.push(self.clean(row)?);
-        }
+        let mut out: Vec<Row> = rows
+            .par_bridge()
+            .map(|row| self.clean(row))
+            .collect::<Result<_>>()?;
+        out.dedup_by_key(|row| row.id);
         Ok(out)
     }
 `

type run struct {
	repo, title, branch, event, mode, outcome string
	pull                                      int
	at                                        time.Time
	fail, flaky, broken                       string // a test's name, or a step's
	going                                     bool
	commit                                    string
}

func (g *GitHub) add(r run) (int64, string) {
	id, name := g.id()+7000, Owner+"/"+r.repo
	if r.commit == "" {
		r.commit = g.sha()
	}
	end := r.at
	jobs, recs := []M{}, []M{}
	checks := []M{}
	todo := []suite{}
	for _, s := range suites[r.repo] {
		switch {
		case s.night == nil && !(s.tier == 3 && r.mode == "pr"):
			todo = append(todo, s)
		case s.night != nil && r.mode == "nightly":
			for _, system := range s.night {
				s.night = []string{system}
				todo = append(todo, s)
			}
		}
	}
	for i, s := range todo {
		ident := s.name
		if len(s.night) == 1 {
			ident += "-" + s.night[0]
		}
		secs := s.secs * (0.85 + g.rnd.Float64()*0.35)
		queued := r.at.Add(time.Duration(10+3*i) * time.Second)
		started := queued.Add(time.Duration(4+g.rnd.IntN(40)) * time.Second)
		done := started.Add(time.Duration(secs * float64(time.Second)))
		tests, state := []M{}, "success"
		for _, t := range s.tests {
			x := M{"id": t, "name": t, "seconds": math.Round(secs/float64(len(s.tests))*(0.4+g.rnd.Float64())*100) / 100, "verdict": "passed", "attempts": 1}
			switch t {
			case r.fail:
				x["verdict"], x["file"], x["line"], x["message"], x["command"] = "failed", "tests/import.rs", 58, message, "standards run "+s.name+" '"+t+"'"
				x["output"] = "reading 3 rows\nworker 2 took row 0\nworker 0 took row 1\n" + message
				state = "failure"
			case r.flaky:
				x["verdict"], x["attempts"], x["message"] = "flaky", 2, "timed out after 5 s: the tile was not drawn"
			}
			tests = append(tests, x)
		}
		steps := []M{{"name": "set up the toolchain", "seconds": 6.2, "ok": true}}
		if r.broken != "" && s.name == "image" {
			steps = append(steps, M{"name": r.broken, "seconds": 61, "ok": false, "error": "registry-1.docker.io answered 503 four times in 60 s"})
			tests = []M{} // standards' own failure is not a red job
		}
		if g.rnd.IntN(25) == 0 {
			steps = append(steps, M{"name": []string{"JavaScript packages", "crates", "browsers (chromium)", "service images"}[g.rnd.IntN(4)], "seconds": 40, "ok": true, "attempts": 2})
		}
		hit := 1
		if g.rnd.IntN(8) == 0 {
			hit = 0
		}
		rec := M{"id": ident, "suite": s.name, "tier": max(1, s.tier), "runner_seconds": secs, "tests": tests, "steps": steps,
			"queue_seconds": started.Sub(queued).Seconds(), "ended_seconds": done.Sub(r.at).Seconds(), "cache_hits": hit, "cache_misses": 1 - hit}
		job := M{"id": g.id() + 90000, "name": "ci / " + ident, "status": "completed", "conclusion": state, "created_at": queued, "started_at": started, "completed_at": done,
			"runner_name": "GitHub Actions 4", "runner_group_name": "GitHub Actions", "html_url": "https://github.com/" + name}
		if r.going && done.After(g.Now) {
			job["conclusion"], job["completed_at"] = nil, nil
			job["status"] = "in_progress"
			if started.After(g.Now) {
				job["status"], job["started_at"] = "queued", nil
			}
		} else {
			recs = append(recs, rec)
			if r.going {
				g.artifact(id, "standards-job-"+ident, rec)
			}
		}
		jobs = append(jobs, job)
		checks = append(checks, job)
		if done.After(end) {
			end = done
		}
	}
	status, conclusion := "completed", map[string]string{"passed": "success", "failed": "failure", "pending": "failure"}[r.outcome]
	if r.going {
		status, conclusion = "in_progress", ""
	} else {
		gate := M{"id": g.id() + 90000, "name": "ci / required", "status": status, "conclusion": conclusion, "created_at": end, "started_at": end.Add(4 * time.Second), "completed_at": end.Add(9 * time.Second), "runner_name": "GitHub Actions 4", "runner_group_name": "GitHub Actions", "html_url": "https://github.com/" + name}
		jobs, checks = append(jobs, gate), append(checks, gate)
		end = end.Add(12 * time.Second)
		rec := M{"version": 1, "repository": name, "run_id": fmt.Sprint(id), "commit": r.commit, "mode": r.mode, "outcome": r.outcome, "started": r.at, "ended": end, "jobs": recs}
		if r.repo == "atlas" && r.mode != "pr" {
			rec["quarantine"] = []M{{"test": "e2e::map > zooms where the pointer is", "since": g.Now.AddDate(0, 0, -3).Format("2006-01-02"), "clean": 11, "needs": 20}}
		}
		g.artifact(id, "standards-record", rec)
	}
	g.jobs[id], g.checks[r.commit] = jobs, checks
	pulls := []M{}
	if r.pull > 0 {
		pulls = append(pulls, M{"number": r.pull})
	}
	g.runs[name] = append([]M{{"id": id, "run_attempt": 1, "display_title": r.title, "head_branch": r.branch, "head_sha": r.commit, "event": r.event, "status": status, "conclusion": conclusion,
		"created_at": r.at, "run_started_at": r.at, "updated_at": end, "html_url": fmt.Sprintf("https://github.com/%s/actions/runs/%d", name, id), "pull_requests": pulls}}, g.runs[name]...)
	return id, r.commit
}

func (g *GitHub) artifact(run int64, name string, v any) {
	if g.artifacts[run] == nil {
		g.artifacts[run] = map[string][]byte{}
	}
	g.artifacts[run][name], _ = json.Marshal(v)
}

func (g *GitHub) open(repo string, number int, title, author, branch, commit, how string, at time.Time) {
	kind := "User"
	if author == "dependabot[bot]" {
		kind = "Bot"
	}
	name := Owner + "/" + repo
	g.pulls[name] = append(g.pulls[name], M{"number": number, "node_id": fmt.Sprintf("PR_%d", number), "title": title, "state": "open", "draft": false, "merged": false, "created_at": at.Add(-2 * time.Hour), "updated_at": at,
		"html_url": fmt.Sprintf("https://github.com/%s/pull/%d", name, number), "mergeable_state": how, "additions": 7, "deletions": 4, "changed_files": 2,
		"body":      "Rows are cleaned on every core, so an import of a whole country takes a quarter of the time.\n\n- `Import::read` hands rows to rayon\n- doubled rows are dropped by their id\n",
		"body_html": description,
		"user":      M{"login": author, "type": kind}, "head": M{"ref": branch, "sha": commit}, "base": M{"ref": "main", "sha": g.sha()}, "merge_commit_sha": g.sha()})
	g.diffs[fmt.Sprintf("%s#%d", name, number)] = []M{
		{"filename": "src/import.rs", "status": "modified", "additions": 5, "deletions": 4, "patch": patch},
		{"filename": "assets/pin.png", "status": "added", "additions": 0, "deletions": 0},
	}
}

// What GitHub makes of a description, with a bit of everything.
const description = `<p dir="auto">Rows are cleaned on every core, so an import of a whole country takes a quarter of the time. Follows <a class="issue-link js-issue-link" href="https://github.com/alex/atlas/pull/210">#210</a>, for <a class="issue-link js-issue-link" href="https://github.com/alex/atlas/issues/198">#198</a>.</p>
<h3 dir="auto">What changed</h3>
<ul dir="auto">
<li><code class="notranslate">Import::read</code> hands rows to <a href="https://github.com/rayon-rs/rayon">rayon</a></li>
<li>doubled rows are dropped by their id</li>
</ul>
<p dir="auto"><img src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='520' height='120'%3E%3Crect width='520' height='120' rx='8' fill='%23dfe8e4'/%3E%3Crect x='20' y='28' width='440' height='22' rx='4' fill='%238a9893'/%3E%3Crect x='20' y='68' width='116' height='22' rx='4' fill='%231c7d4d'/%3E%3C/svg%3E" alt="Seconds an import takes, before and after" style="max-width: 100%;"></p>
<ul class="contains-task-list">
<li class="task-list-item"><input type="checkbox" class="task-list-item-checkbox" disabled="" checked=""> measured on a whole country</li>
<li class="task-list-item"><input type="checkbox" class="task-list-item-checkbox" disabled=""> the export reads the new order</li>
</ul>`

// Said leaves the comment `standards wait` writes: what fresh agents found in a pull request, at a commit of it.
func (g *GitHub) Said(repo string, number int, commit, is, by string, findings ...M) {
	said, err := json.Marshal(M{"v": 1, "head": commit, "read": commit, "is": is, "why": map[bool]string{true: "a part is missing"}[is == "due"], "agents": 2, "agent": "Claude Code", "did": "read the code, used it in 9 ways", "summary": "Retries wait longer each time. I would merge it.", "findings": append([]M{}, findings...)})
	if err != nil {
		panic(err)
	}
	at := fmt.Sprintf("%s/%s#%d/comments", Owner, repo, number)
	g.talk[at] = slices.DeleteFunc(g.talk[at], func(c M) bool { return strings.HasPrefix(c["body"].(string), "<!-- standards:review -->") })
	g.talk[at] = append(g.talk[at], M{"user": user("alex"), "author_association": by, "body": "<!-- standards:review -->\n<!-- standards:reviewed " + strings.ReplaceAll(string(said), "--", "-\\u002d") + " -->\n### Review", "body_html": "<h3>Review</h3>",
		"created_at": g.Now.Add(-15 * time.Minute), "updated_at": g.Now.Add(-15 * time.Minute), "html_url": fmt.Sprintf("https://github.com/%s/%s/pull/%d#issuecomment-9", Owner, repo, number)})
}

// SaidNothing leaves the comment that `standards wait` makes where nobody has reviewed: the change is small, or it is due.
func (g *GitHub) SaidNothing(repo string, number int, commit, is string) {
	at := fmt.Sprintf("%s/%s#%d/comments", Owner, repo, number)
	g.talk[at] = []M{{"user": user("alex"), "author_association": "OWNER", "body": fmt.Sprintf("<!-- standards:review -->\n<!-- standards:reviewed {\"v\":1,\"head\":%q,\"is\":%q,\"why\":\"\"} -->\n### Review", commit, is), "body_html": "<h3>Review</h3>",
		"created_at": g.Now, "updated_at": g.Now, "html_url": "https://github.com/"}}
}

func user(name string) M { return M{"login": name, "avatar_url": ""} }

// New is the fake with its story: twelve weeks of runs, and one of each thing the dashboard shows.
func New(now time.Time) *GitHub {
	g := &GitHub{Now: now.UTC().Truncate(time.Second), files: map[string]string{}, runs: map[string][]M{}, jobs: map[int64][]M{}, notes: map[int64][]M{}, artifacts: map[int64]map[string][]byte{}, pulls: map[string][]M{}, issues: map[string][]M{},
		talk: map[string][]M{}, diffs: map[string][]M{}, checks: map[string][]M{}, Merges: map[string]M{}, Unmerged: map[string]bool{}, release: map[string]M{}, variables: map[string]string{}, App: map[string][]M{}, Branches: map[string]string{}, rnd: rand.New(rand.NewPCG(4, 7))}
	g.routes()
	ago := func(d time.Duration) time.Time { return g.Now.Add(-d) }
	const day = 24 * time.Hour
	for i, r := range []string{"atlas", "lantern", "harbor", "standards", "recipes"} {
		name := Owner + "/" + r
		g.repos = append(g.repos, M{"full_name": name, "private": r == "recipes", "fork": false, "archived": false, "default_branch": "main", "pushed_at": ago(time.Duration(i*i*7+1) * time.Hour)})
		if r != "recipes" {
			g.files[name+"/.github/workflows/ci.yml"] = "jobs:\n  ci:\n    uses: alex/standards/.github/workflows/standards.yml@v2\n"
		}
	}
	g.files[Owner+"/atlas/tests/ci.toml"] = "[release]\npackages = [\"crates\"]\n"
	g.files[Owner+"/standards/standard.toml"] = "[iphone]\nprefix = \"com.example\"\ndomain = \"example.com\"\n\n[iphone.budgets]\nsize_mb = 100\n"
	g.Branches[Owner+"/harbor/standards/pictures-iphone-41"] = strings.Repeat("4", 40)
	g.files[Owner+"/harbor/pictures.json"] = Looks
	for name, shot := range shots() {
		g.files[Owner+"/harbor/"+name] = shot
	}
	titles := []string{"Tiles are read once", "Search says when nothing is found", "Roads that are closed are avoided", "The map keeps its place after a reload", "Imports name the broken file", "Smaller tiles"}
	for d := 60; d > 0; d-- {
		for _, r := range []string{"atlas", "lantern", "harbor"} {
			if g.rnd.IntN(3) > 0 {
				continue
			}
			at := ago(time.Duration(d)*day + time.Duration(g.rnd.IntN(600))*time.Minute)
			x := run{repo: r, title: titles[g.rnd.IntN(len(titles))], branch: "main", event: "push", mode: "main", outcome: "passed", at: at}
			switch g.rnd.IntN(9) {
			case 0:
				x.outcome, x.fail = "failed", suites[r][1].tests[0]
			case 1:
				if r == "atlas" {
					x.flaky = "map > zooms where the pointer is"
				}
			case 2:
				if r == "atlas" && d > 25 {
					x.outcome, x.broken = "pending", "download base images"
				}
			}
			before := x
			before.mode, before.event, before.branch, before.pull, before.at = "pr", "pull_request", "change", 100+d, at.Add(-3*time.Hour)
			g.add(before)
			g.add(x)
		}
	}
	g.add(run{repo: "atlas", title: "Release v1.4.0", branch: "v1.4.0", event: "push", mode: "release", outcome: "passed", at: ago(5 * day)})
	g.add(run{repo: "atlas", title: "CI", branch: "main", event: "schedule", mode: "nightly", outcome: "passed", at: ago(9 * time.Hour), flaky: "map > zooms where the pointer is"})
	g.add(run{repo: "harbor", title: "Workers stop when they are told", branch: "main", event: "push", mode: "main", outcome: "passed", at: ago(30 * time.Hour)})
	g.add(run{repo: "lantern", title: "Drafts are kept offline", branch: "main", event: "push", mode: "main", outcome: "failed", at: ago(50 * time.Minute), fail: "reading > goes on offline"})
	g.add(run{repo: "atlas", title: "Tiles are read once (#210)", branch: "main", event: "push", mode: "main", outcome: "passed", at: ago(2 * time.Hour)})

	id, failed := g.add(run{repo: "atlas", title: "Import rows on every core", branch: "faster-import", event: "pull_request", mode: "pr", pull: 212, outcome: "failed", at: ago(35 * time.Minute), fail: "import::keeps_the_order", flaky: "search > finds a street"})
	g.open("atlas", 212, "Import rows on every core", "alex", "faster-import", failed, "blocked", ago(20*time.Minute))
	_, ready := g.add(run{repo: "harbor", title: "Retries wait longer each time", branch: "backoff", event: "pull_request", mode: "pr", pull: 41, outcome: "passed", at: ago(18 * time.Minute)})
	g.open("harbor", 41, "Retries wait longer each time", "alex", "backoff", ready, "clean", ago(12*time.Minute))
	// Longer ago than the dashboard starts a run again by itself: the interface's tests want it to stay as it is.
	_, held := g.add(run{repo: "atlas", title: "Bump serde from 1.0.219 to 1.0.221", branch: "dependabot/cargo/serde-1.0.221", event: "pull_request", mode: "pr", pull: 211, outcome: "pending", at: ago(26 * time.Hour), broken: "download base images"})
	g.open("atlas", 211, "Bump serde from 1.0.219 to 1.0.221", "dependabot[bot]", "dependabot/cargo/serde-1.0.221", held, "blocked", ago(26*time.Hour-10*time.Minute))
	moving, going := g.add(run{repo: "atlas", title: "A legend for the map", branch: "legend", event: "pull_request", mode: "pr", pull: 213, at: ago(150 * time.Second), going: true})
	g.open("atlas", 213, "A legend for the map", "alex", "legend", going, "blocked", ago(2*time.Minute))
	g.Going = moving
	g.Said("harbor", 41, ready, "done", "OWNER", M{"kind": "bug", "severity": "must", "state": "fixed", "text": "The first retry waits twice.", "how": "A registry that answers with 429 once.", "file": "src/retry.rs", "line": 31},
		M{"kind": "use", "severity": "note", "state": "left", "text": "The wait is not shown while it lasts.", "why": "The next change brings it."})

	// What ended, in another order than GitHub lists it: somebody wrote under the oldest one yesterday.
	for _, p := range []struct {
		repo          string
		number        int
		title, author string
		merged        bool
		ended, last   time.Duration
	}{
		{"harbor", 40, "Workers stop when they are told", "alex", true, 30 * time.Hour, 30 * time.Hour},
		{"atlas", 210, "Tiles are read once", "alex", true, 2 * time.Hour, 2 * time.Hour},
		{"atlas", 207, "Bump rayon from 1.10.0 to 1.11.0", "dependabot[bot]", false, 4 * day, 4 * day},
		{"lantern", 87, "Drafts are kept offline", "alex", true, 50 * time.Minute, 50 * time.Minute},
		{"standards", 12, "One issue for each kind of run", "alex", true, 43 * time.Hour, 43 * time.Hour},
		{"atlas", 150, "Roads that are closed are avoided", "alex", true, 40 * day, day},
	} {
		g.open(p.repo, p.number, p.title, p.author, "change", g.sha(), "unknown", ago(p.last))
		x := g.pulls[Owner+"/"+p.repo][len(g.pulls[Owner+"/"+p.repo])-1]
		x["state"], x["created_at"], x["closed_at"] = "closed", ago(p.ended+5*time.Hour), ago(p.ended)
		if x["merged"] = p.merged; p.merged {
			x["merged_at"] = ago(p.ended)
		}
	}

	at := Owner + "/atlas#212"
	g.talk[at+"/comments"] = []M{{"user": user("github-actions[bot]"), "body": "<!-- standards:report -->\n❌ **1 test failed** of 17 checks.\n\n`import::keeps_the_order` in `tests/import.rs:58`", "body_html": "<p>❌ <strong>1 test failed</strong> of 17 checks.</p><p><code>import::keeps_the_order</code> in <code>tests/import.rs:58</code></p><p><sub><a class=\"commit-link\" href=\"https://github.com/alex/atlas/commit/" + failed + "\"><tt>" + failed[:7] + "</tt></a> · <a href=\"" + fmt.Sprintf("https://github.com/alex/atlas/actions/runs/%d", id) + "\">run</a></sub></p>", "created_at": ago(28 * time.Minute), "html_url": "https://github.com/alex/atlas/pull/212#1"},
		{"user": user("alex"), "body": "The order matters to the export. Collect into slots instead of a list?", "body_html": "<p>The order matters to the export. Collect into slots instead of a list?</p>", "created_at": ago(20 * time.Minute), "html_url": "https://github.com/alex/atlas/pull/212#2"}}
	g.talk[at+"/line"] = []M{{"user": user("alex"), "body": "`dedup_by_key` only drops neighbours.", "body_html": "<p><code>dedup_by_key</code> only drops neighbours.</p>", "path": "src/import.rs", "line": 48, "created_at": ago(19 * time.Minute), "html_url": "https://github.com/alex/atlas/pull/212#3"}}
	g.release[Owner+"/atlas"] = M{"id": 77, "tag_name": "v1.4.0", "html_url": "https://github.com/alex/atlas/releases/tag/v1.4.0", "published_at": ago(5 * day)}
	g.issues[Owner+"/lantern"] = []M{{"number": 88, "title": "CI on main: 1 failure", "body": "<!-- standards:run:main -->", "html_url": "https://github.com/alex/lantern/issues/88", "created_at": ago(44 * time.Minute)}}
	for i, t := range []string{"Retries read the registry's own wait", "Suites share a runner when they are quick", "One issue for each kind of run (#12)", "The first version 2"} {
		g.commits = append(g.commits, M{"sha": g.sha(), "commit": M{"message": t + "\n\nMore.", "committer": M{"date": ago(time.Duration(i*20+3) * time.Hour)}}})
	}
	g.variables[Owner+"/atlas/STANDARD_CHECKLIST"] = `[{"name":"How pull requests are merged","ok":true,"says":""},{"name":"Alerts and secret scanning","ok":true,"says":""},{"name":"What the default branch takes","ok":true,"says":""},{"name":"The files every repository has","ok":false,"says":".githooks/pre-push: pull request #210 brings it"},{"name":"README.md","ok":true,"says":""},{"name":"LICENSE","ok":true,"says":""},{"name":"SECURITY.md","ok":false,"says":"missing"},{"name":"ARCHITECTURE.md","ok":true,"says":""},{"name":"tests/ci.toml","ok":true,"says":""}]`
	g.Channel = g.commits[1]["sha"].(string)
	g.Permissions = M{"contents": "write", "issues": "write", "pull_requests": "write"}
	return g
}
