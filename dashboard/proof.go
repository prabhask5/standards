package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"slices"
)

// A token with the passcode. Who may come in, and what reaches the owner's Mac or iPhones, is no token's to say: one may
// lie in a script, or be found by a program. But an iPhone app shows all that the page does. So such a route takes a token
// that sends the passcode with that very request, in its body: `"proof": {"passcode": "…"}`. It opens nothing for the next
// one, it is counted with everybody's tries, and it is taken out of the body before anything else reads that.

var (
	errProof      = say{403, "This needs your passcode with it.", 0}
	errNotThatOne = say{403, "Not that one.", 0}
	errNoPasscode = say{409, "There is no passcode yet: choose one on the dashboard first.", 0}
)

// heldBack is the answer while no passcode is looked at, with whether the one that was sent had been.
type heldBack struct {
	say
	wrong bool
}

func (w heldBack) Unwrap() error { return w.say }

// proven looks at the passcode that a token sent, and leaves the rest of the body to the route. The token is looked at
// once more right before and right after: one that is stopped meanwhile learns nothing here, and nothing is counted.
func (s *Server) proven(r *http.Request) error {
	data, err := io.ReadAll(r.Body)
	if err != nil {
		return say{400, "The request's body cannot be read.", 0}
	}
	var body map[string]json.RawMessage
	var proof struct {
		Passcode *string `json:"passcode"`
	}
	if len(bytes.TrimSpace(data)) > 0 && json.Unmarshal(data, &body) != nil {
		return say{400, "The request's body cannot be read.", 0}
	}
	if json.Unmarshal(body["proof"], &proof) != nil || proof.Passcode == nil {
		return errProof
	}
	delete(body, "proof")
	rest, err := json.Marshal(body)
	if err != nil {
		return errProof
	}
	if len(body) == 0 { // (a route whose body may be left out finds none)
		rest = nil
	}
	r.Body, r.ContentLength = io.NopCloser(bytes.NewReader(rest)), int64(len(rest))
	held, looked, err := s.look(*proof.Passcode, func() error { return s.notIn(r) })
	if wait, is := err.(say); is && wait.status == http.StatusTooManyRequests {
		return heldBack{wait, looked}
	}
	if errors.Is(err, errWrong) {
		return errNotThatOne
	}
	if err != nil {
		return err
	}
	s.learn(*proof.Passcode)
	*r = *r.WithContext(context.WithValue(r.Context(), provenWith{}, held))
	return nil
}

// provenWith is the passcode as it was kept when a token proved with it that it may.
type provenWith struct{}

// id is what a browser or an app is known by, where something is kept for it.
func (w who) id() string {
	switch {
	case w.browser != nil:
		return w.browser.ID
	case w.token != nil:
		return w.token.ID
	}
	return ""
}

// stop ends a token: it opens nothing any more, its streams end, and what its app registered is forgotten.
func (s *Server) stop(id string) (name string, err error) {
	err = s.store.ChangeAccess(func(a *Access) error {
		i := slices.IndexFunc(a.Tokens, func(t Token) bool { return t.ID == id })
		if i < 0 {
			return errNotThere
		}
		name = a.Tokens[i].Name
		a.Tokens = slices.Delete(a.Tokens, i, i+1)
		return nil
	})
	if err != nil {
		return "", err
	}
	s.hub.check()
	s.forgetStopped()
	return name, nil
}
