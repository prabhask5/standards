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
	go func() {
		for t := range time.Tick(30 * time.Second) {
			s.notify.flush(t)
		}
	}()
	server := &http.Server{Addr: ":" + env("PORT", "8080"), Handler: s.routes(), ReadHeaderTimeout: 10 * time.Second, IdleTimeout: 2 * time.Minute}
	go func() {
		<-ctx.Done()
		end, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		_ = server.Shutdown(end)
	}()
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
	if _, err := store.Settings(); err != nil {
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
	watch := &Watcher{gh: gh, store: store, state: state, hub: hub, notify: notify, standard: standard, wake: make(chan string, 256)}
	files, err := fs.Sub(dist, "dist")
	if err != nil {
		return nil, err
	}
	return &Server{store: store, gh: gh, watch: watch, hub: hub, notify: notify, progress: newProgress(api), guard: &Guard{now: time.Now}, address: address, web: page(http.FS(files)), started: time.Now()}, nil
}

// first says in the log how to set a passcode, until there is one.
func (s *Server) first() error {
	return s.store.Change(func(v *Settings) error {
		if v.Passcode != "" {
			return nil
		}
		if v.SetupKey == "" {
			v.SetupKey = random(9)
		}
		slog.Info("no passcode is set yet: open the dashboard and give it this key", "key", v.SetupKey)
		return nil
	})
}
