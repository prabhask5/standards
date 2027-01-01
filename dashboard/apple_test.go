package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"io"
	"math/big"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"
)

// apns stands in for Apple's push service: HTTP/2 over TLS, with a certificate made for the test. It looks at who says
// that he sends, and accepts, refuses, stumbles or says nothing.
type apns struct {
	t    *testing.T
	key  *AppleKey
	mu   sync.Mutex
	next map[string][]string // what it answers next, by token: "410 Unregistered", "hangs"; then it accepts
	got  []atApple
}

type atApple struct {
	token string
	head  http.Header
	body  struct {
		Aps struct {
			Alert      struct{ Title, Body string }
			Sound      *string
			Badge      *int
			Thread     string `json:"thread-id"`
			Category   string
			Level      string `json:"interruption-level"`
			Event      string
			Timestamp  int64
			Dismissal  int64           `json:"dismissal-date"`
			Type       string          `json:"attributes-type"`
			Attributes json.RawMessage `json:"attributes"`
			ContentIs  json.RawMessage `json:"content-state"`
			Mutable    int             `json:"mutable-content"`
		}
		Sealed string
	}
	size int
}

func (a *apns) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	token := strings.TrimPrefix(r.URL.Path, "/3/device/")
	raw, _ := io.ReadAll(r.Body)
	one := atApple{token: token, head: r.Header, size: len(raw)}
	if err := json.Unmarshal(raw, &one.body); err != nil {
		a.t.Errorf("Apple cannot read %s: %v", raw, err)
	}
	if r.ProtoMajor != 2 || r.Method != http.MethodPost || r.Host != "api.push.apple.com" {
		a.t.Errorf("it came as %s %s at %s", r.Proto, r.Method, r.Host)
	}
	if err := a.proven(r.Header.Get("Authorization")); err != "" {
		a.t.Errorf("who sends is not shown: %s", err)
	}
	a.mu.Lock()
	a.got = append(a.got, one)
	is := "200"
	if next := a.next[token]; len(next) > 0 {
		is, a.next[token] = next[0], next[1:]
	}
	a.mu.Unlock()
	if is == "hangs" {
		<-r.Context().Done()
		return
	}
	code, reason, _ := strings.Cut(is, " ")
	if code != "200" {
		w.WriteHeader(int(must(json.Number(code).Int64())))
		_ = json.NewEncoder(w).Encode(map[string]string{"reason": reason})
	}
}

func (a *apns) proven(said string) string {
	parts := strings.Split(strings.TrimPrefix(said, "bearer "), ".")
	if len(parts) != 3 {
		return said
	}
	var head struct{ Alg, Kid string }
	var claims struct {
		Iss string
		Iat int64
	}
	if json.Unmarshal(must(unbase64(parts[0])), &head) != nil || json.Unmarshal(must(unbase64(parts[1])), &claims) != nil || head.Alg != "ES256" || head.Kid != a.key.ID || claims.Iss != a.key.Team {
		return "it says another key"
	}
	if old := time.Since(time.Unix(claims.Iat, 0)); old < -time.Minute || old > time.Hour {
		return "it is too old"
	}
	sum, sig := sha256.Sum256([]byte(parts[0]+"."+parts[1])), must(unbase64(parts[2]))
	if len(sig) != 64 || !ecdsa.Verify(&a.key.key.PublicKey, sum[:], new(big.Int).SetBytes(sig[:32]), new(big.Int).SetBytes(sig[32:])) {
		return "the signature is wrong"
	}
	return ""
}

func (a *apns) answers(token string, all ...string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.next[token] = all
}

func (a *apns) by(token string) (out []atApple) {
	a.mu.Lock()
	defer a.mu.Unlock()
	for _, g := range a.got {
		if g.token == token {
			out = append(out, g)
		}
	}
	return out
}

// p8 is a key as Apple's file has it.
func p8(key any) string {
	return string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: must(x509.MarshalPKCS8PrivateKey(key))}))
}

// withApple gives a notifier a key made for the test, and an Apple that it reaches in the real one's place.
func withApple(t *testing.T, n *Notifier) *apns {
	t.Helper()
	key := must(readAppleKey("ABC123DEFG", "TEAM123456", p8(must(ecdsa.GenerateKey(elliptic.P256(), rand.Reader)))))
	a := &apns{t: t, key: key, next: map[string][]string{}}

	own := must(ecdsa.GenerateKey(elliptic.P256(), rand.Reader))
	about := &x509.Certificate{SerialNumber: big.NewInt(1), DNSNames: []string{"api.push.apple.com"}, NotBefore: time.Now().Add(-time.Hour), NotAfter: time.Now().Add(time.Hour), IsCA: true, BasicConstraintsValid: true}
	cert := must(x509.CreateCertificate(rand.Reader, about, about, &own.PublicKey, own))
	server := httptest.NewUnstartedServer(a)
	server.EnableHTTP2 = true
	server.TLS = &tls.Config{Certificates: []tls.Certificate{{Certificate: [][]byte{cert}, PrivateKey: own}}}
	server.StartTLS()
	t.Cleanup(server.Close)

	n.apple.takes(key)
	n.apple.pause, n.pause = time.Millisecond, time.Millisecond
	n.apple.client.Timeout = 500 * time.Millisecond
	way := n.apple.client.Transport.(*http.Transport)
	way.Proxy = nil
	way.TLSClientConfig = &tls.Config{RootCAs: x509.NewCertPool()}
	way.TLSClientConfig.RootCAs.AddCert(must(x509.ParseCertificate(cert)))
	way.DialContext = func(ctx context.Context, network, at string) (net.Conn, error) {
		if at != "api.push.apple.com:443" {
			t.Errorf("a push goes to %s", at)
		}
		return (&net.Dialer{}).DialContext(ctx, network, server.Listener.Addr().String())
	}
	t.Cleanup(way.CloseIdleConnections)
	return a
}

var phoneA, phoneB, phoneC = strings.Repeat("a1", 32), strings.Repeat("b2", 32), strings.Repeat("c3", 40)

// What Apple answers is taken for what it says, and none of it is tried for long: whoever sends waits for it.
func TestWhatAppleAnswersIsTakenForWhatItSays(t *testing.T) {
	for name, c := range map[string]struct {
		answers []string
		asked   int
		is      error
	}{
		"taken":            {nil, 1, nil},
		"busy at first":    {[]string{"429 TooManyRequests"}, 2, nil},
		"busy all along":   {[]string{"500 x", "503 Shutdown"}, 2, errApple{503, "Shutdown"}},
		"it says nothing":  {[]string{"hangs", "hangs"}, 2, errAppleDown},
		"gone":             {[]string{"410 Unregistered"}, 1, errPushGone},
		"not known":        {[]string{"400 BadDeviceToken"}, 1, errPushGone},
		"another app's":    {[]string{"400 DeviceTokenNotForTopic"}, 1, errPushGone},
		"refused for good": {[]string{"403 InvalidProviderToken"}, 1, errApple{403, "InvalidProviderToken"}},
		"signed too early": {[]string{"403 ExpiredProviderToken"}, 2, nil},
	} {
		t.Run(name, func(t *testing.T) {
			n := newNotifier(must(openStore(t.TempDir())), "")
			apple := withApple(t, n)
			apple.answers(phoneA, c.answers...)
			err := n.apple.push(t.Context(), ApplePush{token: phoneA, topic: "com.example.x", body: []byte("{}"), now: true, expires: time.Now().Add(time.Hour)})
			if got := len(apple.by(phoneA)); got != c.asked || !errors.Is(err, c.is) {
				t.Errorf("it was asked %d times: %v", got, err)
			}
		})
	}
}

func TestTheKeyOfAnotherKindIsNone(t *testing.T) {
	good := p8(must(ecdsa.GenerateKey(elliptic.P256(), rand.Reader)))
	for _, text := range []string{good, strings.ReplaceAll(good, "\n", `\n`), strings.ReplaceAll(good, "\n", " "), strings.ReplaceAll(good, "\n", "\r\n")} {
		if _, err := readAppleKey("ABC123DEFG", "TEAM123456", text); err != nil {
			t.Errorf("%.40q is refused: %v", text, err)
		}
	}
	for _, c := range [][3]string{{"ABC123DEFG", "TEAM123456", "hello"}, {"ABC123DEFG", "TEAM123456", ""}, {"abc", "TEAM123456", good}, {"ABC123DEFG", "", good},
		{"ABC123DEFG", "TEAM123456", p8(must(ecdsa.GenerateKey(elliptic.P384(), rand.Reader)))}} {
		if _, err := readAppleKey(c[0], c[1], c[2]); err == nil || c[2] != "" && strings.Contains(err.Error(), c[2]) {
			t.Errorf("%.60q: %v", c, err)
		}
	}
	// As a server is told of it, and what a key that is none does to it: nothing.
	t.Setenv("APPLE_PUSH_KEY", good)
	t.Setenv("APPLE_PUSH_KEY_ID", "ABC123DEFG")
	if newNotifier(must(openStore(t.TempDir())), "").apple.key() != nil {
		t.Error("without a team it is taken")
	}
	t.Setenv("APPLE_TEAM_ID", "TEAM123456")
	n := newNotifier(must(openStore(t.TempDir())), "")
	if n.apple.key() == nil {
		t.Fatal("it is not taken")
	}
	now := time.Now()
	first := must(n.apple.proves(now))
	if must(n.apple.proves(now.Add(39*time.Minute))) != first || must(n.apple.proves(now.Add(41*time.Minute))) == first {
		t.Error("who sends is shown with the same token for 40 minutes")
	}
	if parts := strings.Split(first, "."); len(parts) != 3 || len(must(base64.RawURLEncoding.DecodeString(parts[2]))) != 64 {
		t.Errorf("it is %s", first)
	}
}
