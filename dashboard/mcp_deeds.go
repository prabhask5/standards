package main

import (
	"cmp"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"slices"
	"strings"
)

// What a chat can do with a link (mcp.go). Each is one request to this program's own API. Which are lasting is said
// here and nowhere else: an agent has a switch for those, and chat apps ask before they use the tool for them.
//
// What only a browser may do is in no list: the passcode, passkeys, devices, tokens, agents, connecting a Mac or
// letting it do more. The keys of other services and of GitHub are not either, though a token could.

type deed struct {
	name, says string
	on         []string // the kinds of link
	lasting    bool
	asks       func(a *agentAsk, p spot) (method, path string, body any, err error)
	when       func(a *agentAsk, p spot) bool // nothing: always
}

func post(path string, body any) (string, string, any, error) {
	return http.MethodPost, path, body, nil
}

// raw is JSON as it came.
func raw(data []byte) json.RawMessage { return data }

func needs(what string) (string, string, any, error) {
	return "", "", nil, errors.New("say in `with` which " + what)
}

func pullDeed(name, says string, lasting bool, when func(Pull) bool) deed {
	return deed{name, says, []string{"pull"}, lasting, func(a *agentAsk, p spot) (string, string, any, error) {
		return post("pulls/"+p.repo+"/"+p.id+"/"+name, PullDo{Commit: a.in.With.Commit})
	}, func(a *agentAsk, p spot) bool {
		var x PullPage
		return a.get("pulls/"+p.repo+"/"+p.id, &x) != nil || x.Pull == nil || when(*x.Pull)
	}}
}

func runDeed(name, says string, when func(Run) bool) deed {
	return deed{name, says, []string{"run"}, false, func(_ *agentAsk, p spot) (string, string, any, error) {
		return post("runs/"+p.repo+"/"+p.id+"/"+name, nil)
	}, func(a *agentAsk, p spot) bool {
		i := slices.IndexFunc(a.s.watch.runsOf(p.repo), func(r Run) bool { return itoa(r.ID) == p.id })
		return i < 0 || when(a.s.watch.runsOf(p.repo)[i])
	}}
}

func appDeed(name, says string, lasting bool, body func(Args) (any, string)) deed {
	return deed{name, says, []string{"app"}, lasting, func(a *agentAsk, p spot) (string, string, any, error) {
		x, err := a.app(p.id)
		if err != nil {
			return "", "", nil, err
		}
		in, lacks := body(a.in.With)
		if lacks != "" {
			return needs(lacks)
		}
		return post("iphone/"+x.ID+"/"+name, in)
	}, nil}
}

func macDeed(name, says string) deed {
	return deed{name, says, []string{"mac"}, false, func(a *agentAsk, _ spot) (string, string, any, error) {
		return post("mac/"+name, MacDo{Now: a.in.With.Now})
	}, nil}
}

var deeds []deed

func init() {
	isOpen := func(p Pull) bool { return p.State == "open" }
	goes := func(r Run) bool { return r.Ended.IsZero() }
	over := func(r Run) bool { return !r.Ended.IsZero() }
	held := func(on bool, name, says string) deed {
		return deed{name, says, []string{"repo"}, true, func(_ *agentAsk, p spot) (string, string, any, error) {
			return http.MethodPut, "standard", StandardDo{Repo: p.repo, Held: &on}, nil
		}, func(a *agentAsk, p spot) bool {
			var x Standard
			if a.get("standard", &x) != nil {
				return true
			}
			i := slices.IndexFunc(x.Repos, func(h HeldTo) bool { return h.Name == p.repo })
			return i < 0 || x.Repos[i].Held != on
		}}
	}
	quarantine := func(on bool, name, says string) deed {
		return deed{name, says, []string{"test", "repo", "tests"}, false, func(a *agentAsk, p spot) (string, string, any, error) {
			test := cmp.Or(a.in.With.Test, map[bool]string{true: p.id}[p.kind == "test"])
			if test == "" || p.repo == "" {
				return needs("test (suite::id), with the repository's link")
			}
			return post("tests/"+p.repo, TestDo{Test: test, Held: on})
		}, nil}
	}
	deeds = []deed{
		pullDeed("update", "takes in what is new on its base branch", false, isOpen),
		pullDeed("rerun", "runs the failed jobs of its CI again", false, isOpen),
		{"try", "signs what it makes of the iPhone app, to install beside the real one", []string{"pull"}, false, func(a *agentAsk, p spot) (string, string, any, error) {
			var x PullPhone
			if err := a.get("pulls/"+p.repo+"/"+p.id+"/iphone", &x); err != nil {
				return "", "", nil, err
			}
			if x.App == nil {
				return "", "", nil, errors.New("this repository has no iPhone app that was built yet")
			}
			var n int
			_, _ = fmt.Sscan(p.id, &n)
			return post("iphone/"+x.App.ID+"/try", PhoneDo{Pull: n})
		}, func(a *agentAsk, p spot) bool {
			var x PullPhone
			return a.get("pulls/"+p.repo+"/"+p.id+"/iphone", &x) == nil && x.App != nil
		}},
		pullDeed("reopen", "opens it again", false, func(p Pull) bool { return p.State == "closed" }),
		pullDeed("merge", "merges it, where everything passed and fresh agents have reviewed it. with: commit", true, isOpen),
		pullDeed("merge-anyway", "merges it although standards or GitHub could not finish; refused where something of the change failed. with: commit", true, func(p Pull) bool { return p.Merge == "standards" }),
		pullDeed("close", "closes it without merging", true, isOpen),
		pullDeed("delete-branch", "deletes its branch", true, func(p Pull) bool { return p.State != "open" }),
		pullDeed("revert", "opens a pull request that takes it back", true, func(p Pull) bool { return p.State == "merged" }),
		runDeed("rerun", "runs all of it again", over),
		runDeed("rerun-failed", "runs what failed again", func(r Run) bool { return over(r) && r.State != "passed" }),
		runDeed("cancel", "stops it", goes),
		quarantine(true, "quarantine", "its failures decide nothing for now. with: test"),
		quarantine(false, "let-out", "a test in quarantine decides again. with: test"),
		{"let-all-out", "every test in quarantine decides again, of this repository or of all", []string{"repo", "tests"}, false, func(_ *agentAsk, p spot) (string, string, any, error) { return post("tests", TestsDo{Repo: p.repo}) }, nil},
		{"nightly", "runs the night's tests now", []string{"repo"}, false, func(_ *agentAsk, p spot) (string, string, any, error) { return post("repos/"+p.repo+"/nightly", nil) }, nil},
		{"fix", "runs again what failed last night, on the newest code", []string{"repo"}, false, func(_ *agentAsk, p spot) (string, string, any, error) { return post("repos/"+p.repo+"/fix", nil) },
			func(a *agentAsk, p spot) bool {
				r, err := a.s.known(p.repo)
				return err == nil && r.Nightly == "failed"
			}},
		{"suite", "runs one suite. with: suite, system, ref", []string{"repo"}, false, func(a *agentAsk, p spot) (string, string, any, error) {
			if a.in.With.Suite == "" {
				return needs("suite")
			}
			return post("repos/"+p.repo+"/suite", RepoDo{Suite: a.in.With.Suite, System: a.in.With.System, Ref: a.in.With.Ref})
		}, nil},
		{"reconcile", "has its settings looked at, and put right where they differ", []string{"repo"}, false, func(_ *agentAsk, p spot) (string, string, any, error) {
			return post("repos/"+p.repo+"/reconcile", nil)
		}, nil},
		{"command", "runs a shell command on a machine with this repository, as standards machine run does. with: command, system (linux, macos), branch, keep", []string{"repo", "machine"}, false, func(a *agentAsk, p spot) (string, string, any, error) {
			w := a.in.With
			if w.Command == "" {
				return needs("command")
			}
			branch, system := w.Branch, w.System
			if p.kind == "machine" {
				var x MachinePage
				if err := a.get("machines/"+p.repo+"/"+p.id, &x); err != nil {
					return "", "", nil, err
				}
				branch, system = cmp.Or(branch, x.Branch), x.System
			}
			return post("machines", CommandIn{Repo: p.repo, Branch: branch, System: cmp.Or(system, "linux"), Command: w.Command, Keep: w.Keep})
		}, nil},
		{"release", "releases what is on the default branch, once everything passed. with: kind", []string{"repo"}, true, func(a *agentAsk, p spot) (string, string, any, error) {
			if a.in.With.Kind == "" {
				return needs("kind: patch, minor, major or pre")
			}
			return post("repos/"+p.repo+"/release", RepoDo{Kind: a.in.With.Kind})
		}, func(a *agentAsk, p spot) bool { r, err := a.s.known(p.repo); return err == nil && r.Releases }},
		{"withdraw", "takes the latest release back; the one before is the latest again. with: tag", []string{"repo"}, true, func(a *agentAsk, p spot) (string, string, any, error) {
			if a.in.With.Tag == "" {
				return needs("tag")
			}
			return post("repos/"+p.repo+"/withdraw", RepoDo{Tag: a.in.With.Tag})
		}, func(a *agentAsk, p spot) bool { r, err := a.s.known(p.repo); return err == nil && r.Release != nil }},
		held(true, "join", "standards runs its CI and keeps its settings from now on"),
		held(false, "leave", "standards leaves it alone from now on; what is there stays"),
		{"nights", "whether it is tested every night. with: on", []string{"repo"}, true, func(a *agentAsk, p spot) (string, string, any, error) {
			if a.in.With.On == nil {
				return needs("way: on true or false")
			}
			return http.MethodPut, "standard", StandardDo{Repo: p.repo, Nightly: a.in.With.On}, nil
		}, nil},
		appDeed("try", "signs what a pull request makes of it. with: pull", false, func(w Args) (any, string) { return PhoneDo{Pull: w.Pull}, map[bool]string{true: "pull"}[w.Pull == 0] }),
		appDeed("send", "rings the owner's iPhones; pressing it there installs the app. with: pull, for what it makes of it", false, func(w Args) (any, string) { return PhoneDo{Pull: w.Pull}, "" }),
		appDeed("pushes", "whether the owner hears of new versions. with: on", false, func(w Args) (any, string) {
			if w.On == nil {
				return nil, "way: on true or false"
			}
			return PhoneDo{On: *w.On}, ""
		}),
		appDeed("release", "what is merged and in no version yet becomes one. with: kind (minor, patch)", true, func(w Args) (any, string) { return PhoneDo{Kind: cmp.Or(w.Kind, "minor")}, "" }),
		appDeed("back", "an earlier version comes out again as the next one. with: version", true, func(w Args) (any, string) {
			return PhoneDo{Version: w.Version}, map[bool]string{true: "version"}[w.Version == ""]
		}),
		appDeed("withdraw", "takes a version back. with: version", true, func(w Args) (any, string) {
			return PhoneDo{Version: w.Version}, map[bool]string{true: "version"}[w.Version == ""]
		}),
		{"share", "shares apps with somebody, who installs them from a link of their own; a name that is there gets more apps. with: name, apps, note (a line of the owner's on their page)", []string{"apps", "person"}, true, shares, nil},
		{"unshare", "stops sharing: the apps close when they are next opened online. with: name; apps, for only those", []string{"apps", "person"}, true, unshares, nil},
		{"allow", "says yes or no to somebody's new iPhone. with: name, on", []string{"apps", "person"}, true, allows, func(a *agentAsk, _ spot) bool {
			x, err := a.people()
			return err != nil || slices.ContainsFunc(x.People, func(p Person) bool { return p.State == "asks" })
		}},
		{"stop", "ends the machine", []string{"machine"}, false, func(_ *agentAsk, p spot) (string, string, any, error) {
			return post("machines/"+p.repo+"/"+p.id+"/stop", nil)
		}, nil},
		{"stop-command", "ends one command. with: number", []string{"machine"}, false, func(a *agentAsk, p spot) (string, string, any, error) {
			return post(fmt.Sprintf("machines/%s/%s/commands/%d/stop", p.repo, p.id, a.in.With.Number), nil)
		}, nil},
		{"again", "runs a command again. with: number", []string{"machine"}, false, func(a *agentAsk, p spot) (string, string, any, error) {
			return post(fmt.Sprintf("machines/%s/%s/commands/%d/again", p.repo, p.id, a.in.With.Number), nil)
		}, nil},
		{"front", "moves somebody who waits to the front of the line. with: place", []string{"machines"}, false, func(a *agentAsk, _ spot) (string, string, any, error) {
			return post("machines/line/"+url.PathEscape(cmp.Or(a.in.With.Place, "-"))+"/front", nil)
		}, nil},
		{"out", "takes somebody out of the line. with: place", []string{"machines"}, false, func(a *agentAsk, _ spot) (string, string, any, error) {
			return post("machines/line/"+url.PathEscape(cmp.Or(a.in.With.Place, "-"))+"/out", nil)
		}, nil},
		macDeed("pause", "new commands wait. with: now, to end what runs too"),
		macDeed("resume", "it goes on"),
		macDeed("stop", "ends everything that runs there"),
		macDeed("check", "tries everything again"),
		macDeed("clean", "removes what sessions left"),
		{"disconnect", "the Mac is no longer connected; only the owner can connect it again, at the Mac", []string{"mac"}, true, func(*agentAsk, spot) (string, string, any, error) { return http.MethodDelete, "mac", nil, nil }, nil},
		{"move", "has every repository run another commit of standards. with: commit, one of those shown", []string{"standards"}, true, func(a *agentAsk, _ spot) (string, string, any, error) {
			return post("standards/channel", ChannelDo{Commit: a.in.With.Commit})
		}, nil},
		{"take", "takes the new version of standards that waits for a yes", []string{"standards", "settings"}, true, func(*agentAsk, spot) (string, string, any, error) { return post("standard/take", nil) }, func(a *agentAsk, _ spot) bool {
			var x Standard
			return a.get("standard", &x) == nil && x.Newer != ""
		}},
		{"change", "changes settings, one of these at a time. with: settings {auto_patch, auto_minor, merge_anyway, review (on only), notify, updates}", []string{"settings"}, true, func(a *agentAsk, _ spot) (string, string, any, error) {
			x := a.in.With.Settings
			switch {
			case x == nil:
				return needs("settings")
			case x.MergeAnyway != nil:
				return http.MethodPut, "settings/merge-anyway", AnywayDo{On: x.MergeAnyway}, nil
			case x.Review != nil:
				return http.MethodPut, "settings/review", ReviewDo{On: x.Review}, nil
			case x.Updates != nil:
				return http.MethodPut, "standard", StandardDo{Updates: x.Updates}, nil
			}
			body := map[string]any{}
			if x.AutoPatch != nil {
				body["auto_patch"] = *x.AutoPatch
			}
			if x.AutoMinor != nil {
				body["auto_minor"] = *x.AutoMinor
			}
			if len(x.Notify) > 0 {
				body["notify"] = x.Notify
			}
			return http.MethodPut, "settings", body, nil
		}, nil},
	}
}

// deeds says what can be done with a link, by whoever asks.
func (a *agentAsk) deeds(p spot) string {
	daily, lasting, off := []string{}, []string{}, false
	for _, d := range deeds {
		if !slices.Contains(d.on, p.kind) || d.when != nil && !d.when(a, p) {
			continue
		}
		line := "- " + d.name + ": " + d.says
		switch {
		case !a.may(d.lasting):
			off = true
		case d.lasting:
			lasting = append(lasting, line)
		default:
			daily = append(daily, line)
		}
	}
	b := &sheet{}
	if len(daily) > 0 {
		b.say("With standards_do:\n%s", strings.Join(daily, "\n"))
	}
	if len(lasting) > 0 {
		b.say("With standards_do_lasting:\n%s", strings.Join(lasting, "\n"))
	}
	if off {
		b.say("(More can be done here than this connection may. The owner changes that in Settings, Connected agents: %s/settings/agents)", a.s.address)
	}
	return strings.TrimSpace(b.String())
}

func (a *agentAsk) act(lasting bool) (string, error) {
	if !a.may(lasting) {
		return "", fmt.Errorf("this connection may not do that. The owner changes it in Settings, Connected agents: %s/settings/agents", a.s.address)
	}
	p, err := a.link()
	if err != nil {
		return "", err
	}
	can := []string{}
	for _, d := range deeds {
		if !slices.Contains(d.on, p.kind) {
			continue
		}
		if d.name != a.in.Do {
			can = append(can, d.name)
			continue
		}
		if d.lasting != lasting {
			return "", fmt.Errorf("%s is for %s", d.name, map[bool]string{true: "standards_do_lasting", false: "standards_do"}[d.lasting])
		}
		method, path, body, err := d.asks(a, p)
		if err != nil {
			return "", err
		}
		out, err := a.puts(method, path, body)
		if err != nil {
			return "", fmt.Errorf("it was not done. %w", err)
		}
		return "Done: " + d.name + ". " + a.at(p.path()) + "\n" + shorten(strings.TrimSpace(slim(raw(out.Body.Bytes()))), 3000), nil
	}
	return "", fmt.Errorf("there is no %q at this link. What there is: %s", a.in.Do, strings.Join(can, ", "))
}
