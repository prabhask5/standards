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
	"time"
)

const (
	iterations  = 600_000
	sessionLife = 90 * 24 * time.Hour
	cookieName  = "standards"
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
