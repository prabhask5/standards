package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"slices"
	"time"
)

// "Merge anyway" needs GitHub to let the dashboard's App past the rule that main takes only what passed. The
// dashboard's App may not change such a rule, so that whoever gets hold of it cannot switch the protection off.
// It says what the owner wants in a variable of the standards repository; the reconciler, which holds every
// repository's rule, does it, and GitHub takes no App for it that the owner did not install.

const (
	anywayVariable = "STANDARDS_MERGE_ANYWAY"
	anywayEvery    = time.Minute // whether there is something to say again
)

// Anyway is the switch in Settings, and which App it was last said for.
type Anyway struct {
	On  bool  `json:"on"`
	App int64 `json:"app"`
}

// sayAnyway tells the reconciler, and starts it.
func (s *Server) sayAnyway(ctx context.Context, app *App, on bool) error {
	standards := s.watch.whose()
	if standards == "" {
		return errors.New("no repository here runs standards yet, so there is no rule to change")
	}
	value, err := json.Marshal(map[string]any{"app": app.ID, "on": on})
	if err != nil {
		return err
	}
	if err := s.gh.setVariable(ctx, standards, anywayVariable, string(value)); missing(err) {
		return fmt.Errorf("the dashboard's App is not installed on %s: choose it under GitHub, Choose repositories", standards)
	} else if err != nil {
		return err
	}
	if err := s.store.Change(func(v *Settings) error { v.MergeAnyway = &Anyway{on, app.ID}; return nil }); err != nil {
		return err
	}
	s.hub.tell("settings")
	if err := s.dispatch(ctx, standards, "reconcile.yml", "main", map[string]string{}); err != nil {
		return fmt.Errorf("it is kept, and standards does it on its next round, within six hours: it could not be started now (%w)", err)
	}
	return nil
}

// setAnyway is the switch. Only the page has it: an app that was let in may merge, not change what may be merged.
func (s *Server) setAnyway(w http.ResponseWriter, r *http.Request) (Prefs, error) {
	var in struct {
		On *bool `json:"on"`
	}
	if err := read(r, &in); err != nil {
		return Prefs{}, err
	}
	if in.On == nil {
		return Prefs{}, say{400, "say whether it is on"}
	}
	v, err := s.store.Settings()
	if err != nil {
		return Prefs{}, err
	}
	if v.App == nil {
		return Prefs{}, say{409, "the dashboard has no GitHub App yet"}
	}
	err = s.sayAnyway(r.Context(), v.App, *in.On)
	s.done(r, map[bool]string{true: "turn on", false: "turn off"}[*in.On], "Merge anyway", err)
	if err != nil {
		return Prefs{}, refused(err)
	}
	return s.settings(w, r)
}

// keepAnyway says it again when the dashboard was given another App. And a dashboard whose App GitHub lets
// through already, from before there was a switch, finds the switch on.
func (s *Server) keepAnyway(ctx context.Context) {
	v, err := s.store.Settings()
	if err != nil || v.App == nil {
		return
	}
	on := v.MergeAnyway != nil && v.MergeAnyway.On
	if v.MergeAnyway == nil {
		if on = s.watch.lets(v.App.ID); !on {
			return
		}
	} else if v.MergeAnyway.App == v.App.ID {
		return
	}
	if err := s.sayAnyway(ctx, v.App, on); err != nil {
		slog.Warn("standards was not told whether to let the dashboard's App merge anyway", "error", err)
	}
}

// mayAnyway is whether the owner has it on. Without an App it is for GitHub to say.
func (s *Server) mayAnyway() error {
	v, err := s.store.Settings()
	if err != nil || v.App == nil {
		return err
	}
	if v.MergeAnyway == nil || !v.MergeAnyway.On {
		return errors.New("“Merge anyway” is off: it is turned on in the dashboard's Settings")
	}
	return nil
}

// lets is whether the rule of any repository lets an App through, as the reconciler last saw it.
func (w *Watcher) lets(app int64) bool {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	for _, r := range w.state.Repos {
		if slices.ContainsFunc(r.Standard, func(a Asked) bool { return slices.Contains(a.Apps, app) }) {
			return true
		}
	}
	return false
}

// reconciled reads again how every repository stands with the standard, which the reconciler has just looked at.
func (w *Watcher) reconciled() {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	for name := range w.state.Repos {
		w.poke(name + keyAbout)
	}
}
