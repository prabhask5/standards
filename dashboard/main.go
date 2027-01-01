// The standards dashboard: where everything after a push is seen and managed, for every repository
// standards manages. One program without dependencies, with its interface inside it.
package main

import (
	"context"
	"embed"
	"errors"
	"fmt"
	"io/fs"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
	_ "time/tzdata" // the image has no zone files
)

//go:embed all:dist
var dist embed.FS

func env(name, fallback string) string {
	if v := os.Getenv(name); v != "" {
		return v
	}
	return fallback
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == "healthcheck" { // the image has no curl
		client := http.Client{Timeout: 4 * time.Second}
		res, err := client.Get("http://127.0.0.1:" + env("PORT", "8080") + "/health/live")
		if err != nil || res.StatusCode != 200 {
			os.Exit(1)
		}
		return
	}
	if err := run(); err != nil {
		slog.Error("the dashboard stopped", "error", err)
		os.Exit(1)
	}
}

func run() error {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	s, err := newServer(env("DATA_DIR", "/data"), strings.TrimRight(env("ADDRESS", "http://localhost:"+env("PORT", "8080")), "/"),
		env("GITHUB_API", "https://api.github.com"), os.Getenv("GITHUB_TOKEN"), os.Getenv("STANDARDS_REPOSITORY"))
	if err != nil {
		return err
	}
	if err := s.first(); err != nil {
		return err
	}
	go s.watch.run(ctx)
	go s.watch.tend(ctx)
	go s.follow(ctx)
	go s.lines.tend(ctx)
	go s.tendAway(ctx)
	go s.tendKeeper(ctx)
	go s.turns(ctx)
	go s.phonesAgain(ctx)
	go s.connectGiven(ctx, os.Getenv("GITHUB_APP_ID"), os.Getenv("GITHUB_APP_KEY"))
	go func() {
		for t := range time.Tick(30 * time.Second) {
			s.notify.flush(t)
			s.unread(t)
		}
	}()
	go func() {
		for t := range time.Tick(5 * time.Second) {
			s.lookActivities(t)
		}
	}()
	go func() {
		for range time.Tick(anywayEvery) {
			s.keepAnyway(ctx)
			s.keepGate(ctx)
		}
	}()
	server := &http.Server{Addr: ":" + env("PORT", "8080"), Handler: s.routes(), ReadHeaderTimeout: 10 * time.Second, IdleTimeout: 2 * time.Minute}
	server.RegisterOnShutdown(s.hub.close)
	go func() {
		<-ctx.Done()
		end, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		_ = server.Shutdown(end)
	}()
	defer s.lines.outputs() // (what is said in the last second before a new version comes)
	slog.Info("the dashboard is up", "address", s.address)
	if err := server.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}

func newServer(dir, address, api, token, standard string) (*Server, error) {
	store, err := openStore(dir)
	if err != nil {
		return nil, fmt.Errorf("the data directory: %w", err)
	}
	// (Written once more as it was read: what a version before kept in it and this one does not know is gone.)
	if err := store.Change(func(*Settings) error { return nil }); err != nil {
		return nil, fmt.Errorf("settings.json cannot be read: %w", err)
	}
	gh := newGitHub(api, token, func() *App {
		v, err := store.Settings()
		if err != nil {
			return nil
		}
		return v.App
	})
	state := newState()
	if err := store.load("cache.json", state); err != nil {
		slog.Warn("what was known is read again", "error", err)
		state = newState()
	}
	hub, notify := newHub(), newNotifier(store, address)
	notify.hub = hub
	watch := newWatcher(gh, store, state, hub, notify, standard)
	watch.address = address
	files, err := fs.Sub(dist, "dist")
	if err != nil {
		return nil, err
	}
	lines, err := remembered(filepath.Join(dir, "lines"))
	if err != nil {
		return nil, err
	}
	notify.whose = watch.whose
	s := &Server{store: store, gh: gh, watch: watch, hub: hub, notify: notify, progress: newProgress(api), sources: newSources(store), guard: &Guard{store: store, now: time.Now}, address: address, web: page(http.FS(files)), started: time.Now(), turn: make(chan struct{}, 1)}
	s.lines.dir, s.lines.all, s.lines.say = lines.dir, lines.all, s.commandEnded
	watch.gone = s.machineGone
	if err := errors.Join(s.loadMac(), s.loadApps()); err != nil {
		return nil, err
	}
	notify.waits = func() int { return len(s.needs()) }
	return s, nil
}

// connectGiven connects a dashboard that has no App to the one its settings name, so that an empty data
// directory is no reason to make another.
func (s *Server) connectGiven(ctx context.Context, id, key string) {
	if v, err := s.store.Settings(); err != nil || v.App != nil || id == "" || key == "" {
		return
	}
	number, err := strconv.ParseInt(id, 10, 64)
	if err != nil {
		slog.Error("GITHUB_APP_ID is not a number")
		return
	}
	for wait := 5 * time.Second; wait < 10*time.Minute; wait *= 3 {
		if err := s.useApp(ctx, number, key, false); err == nil {
			slog.Info("connected to the GitHub App of GITHUB_APP_ID", "app", number)
			return
		} else {
			slog.Warn("not connected to the GitHub App of GITHUB_APP_ID", "error", err, "again in", wait)
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(wait):
		}
	}
}
