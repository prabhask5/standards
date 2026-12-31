package main

import (
	"context"
	"log/slog"
	"slices"
	"strings"
	"time"
)

// The reconciler runs with nobody watching, so the dashboard tells the owner when it breaks, once, and once that it works
// again. It hears of its runs from GitHub's webhook, and looks with every full round in case one did not come.

// reconcilerIs is what was told last, on the disk: a restart is no reason to say it again.
type reconcilerIs struct {
	Broken int64 `json:"broken,omitempty"` // the run that failed first, while it is broken
	Seen   int64 `json:"seen,omitempty"`
}

func (w *Watcher) lookAtReconciler(ctx context.Context) {
	repo := w.whose()
	if repo == "" {
		return
	}
	var got struct {
		Runs []struct {
			ghRun
			Actor struct {
				Type string `json:"type"`
			} `json:"actor"`
		} `json:"workflow_runs"`
	}
	if err := w.gh.Get(ctx, "repos/"+repo+"/actions/workflows/reconcile.yml/runs?status=completed&per_page=20", &got); err != nil {
		if !missing(err) {
			slog.Warn("the reconciler's runs could not be read", "error", err)
		}
		return
	}
	w.broken.Lock()
	defer w.broken.Unlock()
	var is reconcilerIs
	if err := w.store.load("reconciler.json", &is); err != nil {
		slog.Warn("how the reconciler stood cannot be read", "error", err)
	}
	was := is
	for _, r := range slices.Backward(got.Runs) {
		if r.ID <= is.Seen {
			continue
		}
		is.Seen = r.ID
		x := reconcilerNotice(repo, r.URL, r.Conclusion == "success")
		switch {
		case r.Conclusion == "success" && is.Broken != 0:
			w.notify.say("reconciler works "+itoa(is.Broken), x)
			is.Broken = 0
		case (r.Conclusion == "failure" || r.Conclusion == "timed_out") && is.Broken == 0:
			// (Whoever started one by hand sees what becomes of it.)
			if r.Event == "workflow_dispatch" && r.Actor.Type != "Bot" || time.Since(r.Updated) > news {
				continue
			}
			is.Broken, x.Text = r.ID, w.whyReconciler(ctx, repo, r.ID)
			w.notify.say("reconciler "+itoa(r.ID), x)
		}
	}
	if is != was {
		if err := w.store.save("reconciler.json", is); err != nil {
			slog.Error("how the reconciler stands could not be kept", "error", err)
		}
	}
}

// note is an annotation: what a job said of itself, in one line.
type note struct {
	Level   string `json:"annotation_level"`
	Title   string `json:"title"`
	Message string `json:"message"`
}

// failures are those a job left that failed. That its program ended with a number is GitHub's own, and says nothing.
func (w *Watcher) failures(ctx context.Context, repo string, job int64) []note {
	var all []note
	if w.gh.Get(ctx, "repos/"+repo+"/check-runs/"+itoa(job)+"/annotations", &all) != nil {
		return nil
	}
	return slices.DeleteFunc(all, func(a note) bool {
		return a.Level != "failure" || strings.HasPrefix(a.Message, "Process completed with exit code")
	})
}

// whyReconciler is at which repository and step it failed, in one line. It writes that as an annotation of its job.
func (w *Watcher) whyReconciler(ctx context.Context, repo string, run int64) string {
	otherwise := "The run says why. What it holds in order stays as it is until then."
	jobs, err := w.jobs(ctx, repo, run)
	if err != nil {
		return otherwise
	}
	for _, j := range jobs {
		if j.State != "failed" {
			continue
		}
		where := []string{}
		for _, a := range w.failures(ctx, repo, j.ID) {
			if a.Title != "" {
				where = append(where, a.Title+": "+strings.TrimSpace(strings.SplitN(a.Message, "\n", 2)[0]))
			}
		}
		if len(where) > 0 {
			return "At " + where[0] + map[bool]string{true: " (and " + itoa(int64(len(where)-1)) + " more)"}[len(where) > 1]
		}
	}
	return otherwise
}

// reconcilerNotice says that it broke, and later that it works; why is added by whoever knows.
func reconcilerNotice(repo, url string, works bool) Notice {
	x := Notice{Kind: "system", What: "reconciler", Mood: "bad", Title: "The reconciler failed", Link: "/standards", URL: url, Repo: repo, Go: &Go{"See the run", url}, Thing: "reconciler"}
	if works {
		x.Mood, x.Title, x.Text, x.Go = "good", "The reconciler works again", "Every repository is held to the standard again.", nil
	}
	return x
}
