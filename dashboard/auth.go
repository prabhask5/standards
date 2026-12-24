package main

import (
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	iterations  = 600_000
	sessionLife = 90 * 24 * time.Hour
	cookieName  = "standards"
	freeTries   = 5 // wrong passcodes before waiting begins
)

func random(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err) // the system has no randomness: nothing here would be safe
	}
	return base64.RawURLEncoding.EncodeToString(b)
}

func hashPasscode(code string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key, err := pbkdf2.Key(sha256.New, code, salt, iterations, 32)
	if err != nil {
		return "", err
	}
	return fmt.Sprintf("pbkdf2$%d$%s$%s", iterations, hex.EncodeToString(salt), hex.EncodeToString(key)), nil
}

func checkPasscode(stored, code string) bool {
	p := strings.Split(stored, "$")
	if len(p) != 4 || p[0] != "pbkdf2" {
		return false
	}
	n, err := strconv.Atoi(p[1])
	salt, err2 := hex.DecodeString(p[2])
	want, err3 := hex.DecodeString(p[3])
	if errors.Join(err, err2, err3) != nil || n < 1 {
		return false
	}
	got, err := pbkdf2.Key(sha256.New, code, salt, n, len(want))
	return err == nil && subtle.ConstantTimeCompare(got, want) == 1
}

func fingerprint(token string) string {
	h := sha256.Sum256([]byte(token))
	return hex.EncodeToString(h[:])
}

// Guard slows down whoever guesses. One count for everyone: there is one owner, so an address says
// nothing, and a guesser with many of them is held as well. A session that exists is not affected.
type Guard struct {
	mu    sync.Mutex
	wrong int
	until time.Time
	now   func() time.Time
}

func (g *Guard) wait() time.Duration {
	g.mu.Lock()
	defer g.mu.Unlock()
	return max(0, g.until.Sub(g.now()))
}

func (g *Guard) failed() {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.wrong++
	if over := g.wrong - freeTries; over >= 0 {
		g.until = g.now().Add(min(time.Hour, 30*time.Second<<min(over, 7)))
	}
}

func (g *Guard) passed() {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.wrong, g.until = 0, time.Time{}
}

// begin makes a session and gives its cookie.
func (s *Server) begin(w http.ResponseWriter, r *http.Request) error {
	token, end := random(32), time.Now().Add(sessionLife)
	err := s.store.Change(func(v *Settings) error {
		for k, until := range v.Sessions {
			if t, err := time.Parse(time.RFC3339, until); err != nil || time.Now().After(t) {
				delete(v.Sessions, k)
			}
		}
		v.Sessions[fingerprint(token)] = end.UTC().Format(time.RFC3339)
		return nil
	})
	if err != nil {
		return err
	}
	http.SetCookie(w, &http.Cookie{Name: cookieName, Value: token, Path: "/", Expires: end, HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: secure(r)})
	return nil
}

func secure(r *http.Request) bool {
	return r.TLS != nil || r.Header.Get("X-Forwarded-Proto") == "https"
}

// token is what a request presents: an app's bearer token, which no browser adds by itself, or the browser's
// cookie.
func token(r *http.Request) (value string, cookie bool) {
	if value, is := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer "); is {
		return value, false
	}
	if c, err := r.Cookie(cookieName); err == nil {
		return c.Value, true
	}
	return "", false
}

func (s *Server) signedIn(r *http.Request) bool {
	t, cookie := token(r)
	if !cookie {
		d, err := s.device(r)
		return err == nil && d != nil
	}
	v, err := s.store.Settings()
	if err != nil {
		return false
	}
	until, err := time.Parse(time.RFC3339, v.Sessions[fingerprint(t)])
	return err == nil && time.Now().Before(until)
}

// sameSite refuses a change another site's page asks for with the owner's cookie.
func sameSite(r *http.Request) bool {
	if r.Method == http.MethodGet || r.Method == http.MethodHead {
		return true
	}
	if _, cookie := token(r); !cookie {
		return true // nothing a browser adds by itself
	}
	switch r.Header.Get("Sec-Fetch-Site") {
	case "same-origin":
		return true
	case "":
		o, err := url.Parse(r.Header.Get("Origin"))
		return err == nil && o.Host == r.Host
	}
	return false
}
