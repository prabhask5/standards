package main

import (
	"cmp"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"slices"
	"strings"
	"sync"
	"syscall"
	"time"
)

// Agents that are connected: Claude, ChatGPT, whatever speaks the Model Context Protocol (mcp.go). The owner says yes on
// a page of this dashboard, behind its sign-in, and to what: reading always, everyday actions and lasting ones each with
// a switch. The program then gets a word that is good for an hour, and one to have the next with (OAuth 2.1, with PKCE).
//
//	/.well-known/oauth-…     what a program has to know, open
//	/oauth/register          a program says who it is, open (one that has a page about itself names that instead)
//	/oauth/authorize         the page, behind whatever stands in front of the dashboard
//	/oauth/token             words, open
//
// It has a file of its own, as access.json has, and for the same reason.

const (
	agentsFile   = "agents.json"
	agentWord    = "sta_"
	agentNext    = "str_"
	wordLasts    = time.Hour
	nextStays    = 2 * time.Minute // the word before the last still brings a new one: an answer can be lost on its way
	askLasts     = 10 * time.Minute
	codeLasts    = 2 * time.Minute
	programsMost = 200
	newProgram   = 10 * time.Minute // … and stays this long at least: its owner may be reading the page that asks
	idleProgram  = 24 * time.Hour   // a program that registered and was never let in is forgotten
)

// Agents is the file.
type Agents struct {
	Key      string    `json:"key,omitempty"` // what the words that renew are made with
	Programs []Program `json:"programs,omitempty"`
	Agents   []Agent   `json:"agents,omitempty"`
}

// Program is one that said who it is.
type Program struct {
	ID    string    `json:"id"`
	Name  string    `json:"name"`
	Backs []string  `json:"backs"` // where it may be answered to
	Made  time.Time `json:"made"`
}

// Agent is one the owner let in.
type Agent struct {
	ID      string    `json:"id"`
	Name    string    `json:"name"`
	Host    string    `json:"host"` // where it was answered to, which is how one knows whose it is
	Program string    `json:"program"`
	Daily   bool      `json:"daily"`
	Lasting bool      `json:"lasting"`
	Words   []aWord   `json:"words,omitempty"`
	Next    string    `json:"next"`
	Before  aWord     `json:"before,omitzero"`
	Made    time.Time `json:"made"`
	Seen    time.Time `json:"seen,omitzero"`
}

type aWord struct {
	Print string    `json:"print"`
	Until time.Time `json:"until"`
}

func (s *Store) Agents() (a Agents, err error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	err = s.load(agentsFile, &a)
	return a, err
}

func (s *Store) ChangeAgents(change func(*Agents) error) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	var a Agents
	if err := s.load(agentsFile, &a); err != nil {
		return err
	}
	if err := change(&a); err != nil {
		return err
	}
	return s.save(agentsFile, a)
}

// letting is who asks to be let in now, and who was a moment ago. A restart forgets them: the program asks again.
type letting struct {
	mu    sync.Mutex
	asks  map[string]*wishing
	codes map[string]*wishing
}

type wishing struct {
	program  Program
	back     string
	state    string
	proof    string // of the word that only the program knows (PKCE, S256)
	until    time.Time
	daily    bool
	lasting  bool
	answered bool
}

func (l *letting) tidy(now time.Time) {
	for _, m := range []map[string]*wishing{l.asks, l.codes} {
		for k, a := range m {
			if now.After(a.until) {
				delete(m, k)
			}
		}
	}
	if l.asks == nil {
		l.asks, l.codes = map[string]*wishing{}, map[string]*wishing{}
	}
}

func (s *Server) agentRoutes(m *http.ServeMux) {
	for _, at := range []string{"/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"} {
		m.HandleFunc("GET "+at, func(w http.ResponseWriter, _ *http.Request) {
			toProgram(w, 200, some{"resource": s.address + "/mcp", "authorization_servers": []string{s.address}, "bearer_methods_supported": []string{"header"}, "resource_name": "standards"})
		})
	}
	for _, at := range []string{"/.well-known/oauth-authorization-server", "/.well-known/oauth-authorization-server/mcp"} {
		m.HandleFunc("GET "+at, func(w http.ResponseWriter, _ *http.Request) {
			toProgram(w, 200, some{"issuer": s.address, "authorization_endpoint": s.address + "/oauth/authorize", "token_endpoint": s.address + "/oauth/token", "registration_endpoint": s.address + "/oauth/register",
				"response_types_supported": []string{"code"}, "grant_types_supported": []string{"authorization_code", "refresh_token"}, "code_challenge_methods_supported": []string{"S256"},
				"token_endpoint_auth_methods_supported": []string{"none"}, "client_id_metadata_document_supported": true, "authorization_response_iss_parameter_supported": true})
		})
	}
	m.HandleFunc("POST /oauth/register", s.registers)
	m.HandleFunc("POST /oauth/token", s.givesWords)
	m.HandleFunc("/mcp", s.mcp)
	serve(s, m, pages, "POST /api/v1/agents/asks", about{id: "agentAsks", says: "A program wants to be connected: who it is, as its address said. Nothing is allowed by it.", takes: AgentAsks{}}, s.agentAsks)
	serve(s, m, pages, "POST /api/v1/agents/asks/{id}", about{id: "answerAgent", says: "Lets it in, or not, and to what. Answers where the browser has to go next.", path: idOf, takes: AgentAnswer{}}, s.agentAnswer)
	serve(s, m, pages, "GET /api/v1/agents", about{id: "agents", says: "The programs that are connected, the one that was used last first."}, s.agentList)
	serve(s, m, pages, "POST /api/v1/agents/read", about{proof: true, id: "agentsForApp", says: "The same as `GET agents`, for a token: a GET has no body, and the passcode goes nowhere else."}, s.agentList)
	serve(s, m, pages, "PUT /api/v1/agents/{id}", about{proof: true, id: "changeAgent", says: "What one may do from now on.", path: idOf, takes: AgentMay{}}, s.agentChange)
	serve(s, m, pages, "DELETE /api/v1/agents/{id}", about{proof: true, id: "dropAgent", says: "Disconnects one, at once.", path: idOf}, s.agentDrop)
}

func toProgram(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
}

func notGiven(w http.ResponseWriter, word, why string) {
	toProgram(w, 400, some{"error": word, "error_description": why})
}

// mayBack says whether a program may be answered at an address: over https, or on the owner's own computer.
func mayBack(to string) bool {
	u, err := url.Parse(to)
	if err != nil || u.Host == "" || u.Fragment != "" || u.User != nil {
		return false
	}
	return u.Scheme == "https" || u.Scheme == "http" && here(u.Hostname())
}

func here(host string) bool { return host == "localhost" || host == "127.0.0.1" || host == "::1" }

// registers takes a program's word on who it is. It opens nothing: the owner sees the address it is answered at.
func (s *Server) registers(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Name  string   `json:"client_name"`
		Backs []string `json:"redirect_uris"`
	}
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 32<<10)).Decode(&in); err != nil || len(in.Backs) == 0 || len(in.Backs) > 10 || slices.ContainsFunc(in.Backs, func(b string) bool { return len(b) > 500 || !mayBack(b) }) {
		notGiven(w, "invalid_redirect_uri", "say in redirect_uris where you are answered, over https")
		return
	}
	now := time.Now().UTC()
	p := Program{ID: "p_" + random(18), Name: cmp.Or(called(in.Name), "A program"), Backs: in.Backs, Made: now}
	err := s.store.ChangeAgents(func(a *Agents) error {
		used := func(id string) bool {
			return slices.ContainsFunc(a.Agents, func(x Agent) bool { return x.Program == id })
		}
		a.Programs = slices.DeleteFunc(a.Programs, func(x Program) bool { return now.Sub(x.Made) > idleProgram && !used(x.ID) })
		for len(a.Programs) >= programsMost { // (anybody may register: the oldest that was never let in goes)
			i := slices.IndexFunc(a.Programs, func(x Program) bool { return !used(x.ID) && now.Sub(x.Made) > newProgram })
			if i < 0 {
				return say{429, "too many programs register just now", 600}
			}
			a.Programs = slices.Delete(a.Programs, i, i+1)
		}
		a.Programs = append(a.Programs, p)
		return nil
	})
	if err != nil {
		toProgram(w, 429, some{"error": "temporarily_unavailable", "error_description": err.Error()})
		return
	}
	toProgram(w, 201, some{"client_id": p.ID, "client_id_issued_at": now.Unix(), "client_name": p.Name, "redirect_uris": p.Backs, "grant_types": []string{"authorization_code", "refresh_token"},
		"response_types": []string{"code"}, "token_endpoint_auth_method": "none"})
}

// abroad reads a page of the internet, and nothing of the network this program runs in.
var abroad = &http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	Transport: &http.Transport{Proxy: nil, DisableKeepAlives: true, DialContext: (&net.Dialer{Timeout: 5 * time.Second, Control: func(_, address string, _ syscall.RawConn) error {
		at, err := netip.ParseAddrPort(address)
		if err != nil || !outside(at.Addr().Unmap()) {
			return errors.New("that is no address of the internet")
		}
		return nil
	}}).DialContext}}

var kept4 = []netip.Prefix{netip.MustParsePrefix("100.64.0.0/10"), netip.MustParsePrefix("192.0.0.0/24"), netip.MustParsePrefix("198.18.0.0/15"), netip.MustParsePrefix("240.0.0.0/4"), netip.MustParsePrefix("64:ff9b::/96")}

func outside(a netip.Addr) bool {
	return a.IsGlobalUnicast() && !a.IsPrivate() && !a.IsLoopback() && !a.IsLinkLocalUnicast() && !slices.ContainsFunc(kept4, func(p netip.Prefix) bool { return p.Contains(a) })
}

// aboutProgram reads what a program says of itself at the address it names itself by.
var aboutProgram = func(ctx context.Context, id string) (p Program, err error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, id, nil)
	if err != nil {
		return p, err
	}
	req.Header.Set("Accept", "application/json")
	res, err := abroad.Do(req)
	if err != nil {
		return p, err
	}
	defer res.Body.Close()
	var is struct {
		ID    string   `json:"client_id"`
		Name  string   `json:"client_name"`
		Backs []string `json:"redirect_uris"`
	}
	if res.StatusCode != 200 {
		return p, errors.New("it says nothing about itself there")
	}
	if err := json.NewDecoder(io.LimitReader(res.Body, 64<<10)).Decode(&is); err != nil || is.ID != id {
		return p, errors.New("what it says about itself there is about another")
	}
	return Program{ID: id, Name: cmp.Or(called(is.Name), "A program"), Backs: is.Backs}, nil
}

func (s *Server) program(ctx context.Context, id string) (Program, error) {
	if u, err := url.Parse(id); err == nil && u.Scheme == "https" && u.Host != "" && len(u.Path) > 1 && len(id) < 500 {
		p, err := aboutProgram(ctx, id)
		if err != nil {
			return p, say{409, "Who this program is could not be read at " + u.Host + ". Try to connect it again.", 0}
		}
		return p, nil
	}
	a, err := s.store.Agents()
	if err != nil {
		return Program{}, err
	}
	if i := slices.IndexFunc(a.Programs, func(p Program) bool { return p.ID == id }); i >= 0 {
		return a.Programs[i], nil
	}
	return Program{}, say{404, "This program is not known here any more. Connect it again from its side.", 0}
}

// answers is whether a program may be answered at this address: one it named. The port of one on the owner's own
// computer is another each time.
func (p Program) answers(back string) bool {
	return mayBack(back) && slices.ContainsFunc(p.Backs, func(b string) bool {
		if b == back {
			return true
		}
		x, err1 := url.Parse(b)
		y, err2 := url.Parse(back)
		return err1 == nil && err2 == nil && here(x.Hostname()) && x.Scheme == "http" && y.Scheme == "http" && x.Hostname() == y.Hostname() && x.Path == y.Path
	})
}

// AgentAsks is what stands in the address a program sends the browser to.
type AgentAsks struct {
	Client    string `json:"client_id"`
	Back      string `json:"redirect_uri"`
	Response  string `json:"response_type"`
	Challenge string `json:"code_challenge"`
	Method    string `json:"code_challenge_method"`
	State     string `json:"state,omitempty"`
	Resource  string `json:"resource,omitempty"`
}

// AgentAsking is what the page shows of it.
type AgentAsking struct {
	ID   string `json:"id"`
	Name string `json:"name"`
	Host string `json:"host"` // where it is answered to
}

func (s *Server) agentAsks(_ http.ResponseWriter, r *http.Request) (AgentAsking, error) {
	var in AgentAsks
	if err := read(r, &in); err != nil {
		return AgentAsking{}, err
	}
	p, err := s.program(r.Context(), in.Client)
	if err != nil {
		return AgentAsking{}, err
	}
	switch {
	case !p.answers(in.Back):
		return AgentAsking{}, say{409, "This program wants to be answered at an address that it did not name before. Nothing was allowed.", 0}
	case in.Response != "code" || in.Method != "S256" || len(in.Challenge) < 43 || len(in.Challenge) > 128 || len(in.State) > 2000:
		return AgentAsking{}, say{409, "This program does not ask the way it has to. Nothing was allowed.", 0}
	case in.Resource != "" && strings.TrimRight(in.Resource, "/") != s.address+"/mcp" && strings.TrimRight(in.Resource, "/") != s.address:
		return AgentAsking{}, say{409, "This program means another dashboard. Nothing was allowed.", 0}
	}
	to, _ := url.Parse(in.Back)
	id, now := random(18), time.Now()
	s.letting.mu.Lock()
	defer s.letting.mu.Unlock()
	s.letting.tidy(now)
	s.letting.asks[id] = &wishing{program: p, back: in.Back, state: in.State, proof: in.Challenge, until: now.Add(askLasts)}
	return AgentAsking{id, p.Name, to.Host}, nil
}

// AgentMay is what an agent may do beside reading.
type AgentMay struct {
	Daily   bool `json:"daily"`
	Lasting bool `json:"lasting"`
}

// AgentAnswer is the owner's.
type AgentAnswer struct {
	Yes bool `json:"yes"`
	AgentMay
}

// AgentGoes is where the browser goes with it.
type AgentGoes struct {
	To string `json:"to"`
}

func (s *Server) agentAnswer(_ http.ResponseWriter, r *http.Request) (AgentGoes, error) {
	var in AgentAnswer
	if err := read(r, &in); err != nil {
		return AgentGoes{}, err
	}
	s.letting.mu.Lock()
	defer s.letting.mu.Unlock()
	now := time.Now()
	s.letting.tidy(now)
	ask := s.letting.asks[r.PathValue("id")]
	if ask == nil {
		return AgentGoes{}, say{404, "It asked too long ago. Connect it again from its side.", 0}
	}
	delete(s.letting.asks, r.PathValue("id"))
	to, err := url.Parse(ask.back)
	if err != nil {
		return AgentGoes{}, err
	}
	q := to.Query()
	if ask.state != "" {
		q.Set("state", ask.state)
	}
	q.Set("iss", s.address)
	if in.Yes {
		code := random(32)
		ask.daily, ask.lasting, ask.until = in.Daily, in.Lasting, now.Add(codeLasts)
		s.letting.codes[fingerprint(code)] = ask
		q.Set("code", code)
	} else {
		q.Set("error", "access_denied")
	}
	to.RawQuery = q.Encode()
	return AgentGoes{to.String()}, nil
}

// renewing is the word that brings an agent its next ones. It is made of the one before and of a key that only this
// program has: an answer can be lost on its way, so a program may ask with the same one again, and gets the same next one.
// It says whose it is and shows that it was made here, so that one from long ago is known without a list of them.
func renewing(key, id, from string) string {
	it := id + "." + sealed(key, "after", from)[:22]
	return agentNext + it + "." + sealed(key, "is", it)
}

func sealed(key string, of ...string) string {
	mac := hmac.New(sha256.New, []byte(key))
	mac.Write([]byte(strings.Join(of, " ")))
	return base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
}

// whoseWord is the agent such a word was made for, once.
func whoseWord(key, word string) string {
	p := strings.Split(strings.TrimPrefix(word, agentNext), ".")
	if key == "" || len(p) != 3 || !strings.HasPrefix(word, agentNext) || !hmac.Equal([]byte(p[2]), []byte(sealed(key, "is", p[0]+"."+p[1]))) {
		return ""
	}
	return p[0]
}

// words gives an agent new ones, for the one that brings them; the first time that is none. The ones before end by
// themselves.
func (a *Agent) words(key, from string, now time.Time) some {
	word, next := agentWord+random(32), renewing(key, a.ID, cmp.Or(from, random(32)))
	a.Words = append(slices.DeleteFunc(a.Words, func(w aWord) bool { return now.After(w.Until) }), aWord{fingerprint(word), now.Add(wordLasts)})
	if len(a.Words) > 10 {
		a.Words = a.Words[len(a.Words)-10:]
	}
	if from != "" && fingerprint(from) == a.Next {
		a.Before = aWord{a.Next, now.Add(nextStays)}
	}
	a.Next, a.Seen = fingerprint(next), now
	return some{"access_token": word, "token_type": "Bearer", "expires_in": int(wordLasts.Seconds()), "refresh_token": next}
}

func (s *Server) givesWords(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, 16<<10)
	if err := r.ParseForm(); err != nil {
		notGiven(w, "invalid_request", "not a form")
		return
	}
	now := time.Now().UTC()
	switch f := r.PostForm; f.Get("grant_type") {
	case "authorization_code":
		mark := fingerprint(f.Get("code"))
		s.letting.mu.Lock()
		s.letting.tidy(now)
		ask := s.letting.codes[mark]
		again := ask != nil && ask.answered
		if ask != nil {
			ask.answered = true
		}
		s.letting.mu.Unlock()
		sum := sha256.Sum256([]byte(f.Get("code_verifier")))
		switch {
		case ask == nil || ask.program.ID != f.Get("client_id") || ask.back != f.Get("redirect_uri") || base64.RawURLEncoding.EncodeToString(sum[:]) != ask.proof:
			notGiven(w, "invalid_grant", "this code is not good, or not good any more")
			return
		case again: // somebody else has it too: neither keeps what it opened
			_ = s.store.ChangeAgents(func(a *Agents) error {
				a.Agents = slices.DeleteFunc(a.Agents, func(x Agent) bool { return x.ID == mark[:16] })
				return nil
			})
			notGiven(w, "invalid_grant", "this code was used already")
			return
		}
		to, _ := url.Parse(ask.back)
		one := Agent{ID: mark[:16], Name: ask.program.Name, Host: to.Host, Program: ask.program.ID, Daily: ask.daily, Lasting: ask.lasting, Made: now}
		var said some
		if err := s.store.ChangeAgents(func(a *Agents) error {
			a.Key = cmp.Or(a.Key, random(32))
			said = one.words(a.Key, "", now)
			a.Agents = append(a.Agents, one)
			return nil
		}); err != nil {
			toProgram(w, 503, some{"error": "temporarily_unavailable"})
			return
		}
		s.done(r, "connect an agent", one.Name, nil)
		s.hub.tell("agents")
		toProgram(w, 200, said)
	case "refresh_token":
		var said some
		from := f.Get("refresh_token")
		mark, ended := fingerprint(from), ""
		err := s.store.ChangeAgents(func(a *Agents) error {
			i := slices.IndexFunc(a.Agents, func(x Agent) bool {
				return x.Next == mark || x.Before.Print == mark && now.Before(x.Before.Until)
			})
			if i < 0 || f.Get("client_id") != "" && f.Get("client_id") != a.Agents[i].Program {
				// One that is over: whoever has it now, or whoever renewed before them, is not who was let in. Neither stays.
				if i = slices.IndexFunc(a.Agents, func(x Agent) bool { return x.ID == whoseWord(a.Key, from) }); i >= 0 {
					ended = a.Agents[i].Name
					a.Agents = slices.Delete(a.Agents, i, i+1)
					return nil
				}
				return errNotThere
			}
			a.Key = cmp.Or(a.Key, random(32))
			said = a.Agents[i].words(a.Key, from, now)
			return nil
		})
		if ended != "" && err == nil {
			s.done(r, "disconnect an agent", ended+": a word of it came twice", nil)
			s.hub.tell("agents")
			err = errNotThere
		}
		if errors.Is(err, errNotThere) {
			notGiven(w, "invalid_grant", "it was disconnected, or this was used already")
			return
		} else if err != nil {
			toProgram(w, 503, some{"error": "temporarily_unavailable"})
			return
		}
		toProgram(w, 200, said)
	default:
		notGiven(w, "unsupported_grant_type", "authorization_code or refresh_token")
	}
}

// agentBy is the agent whose word this is, or nobody. An error says that it cannot be looked up now.
func (s *Server) agentBy(word string) (*Agent, error) {
	if !strings.HasPrefix(word, agentWord) {
		return nil, nil
	}
	all, err := s.store.Agents()
	if err != nil {
		return nil, err
	}
	mark, now := fingerprint(word), time.Now().UTC()
	for _, a := range all.Agents {
		if slices.ContainsFunc(a.Words, func(w aWord) bool { return w.Print == mark && now.Before(w.Until) }) {
			if now.Sub(a.Seen) > seenEvery {
				_ = s.store.ChangeAgents(func(all *Agents) error {
					for i := range all.Agents {
						if all.Agents[i].ID == a.ID {
							all.Agents[i].Seen = now
						}
					}
					return nil
				})
				s.hub.tell("agents")
			}
			return &a, nil
		}
	}
	return nil, nil
}

// AgentLine is one as Settings lists it.
type AgentLine struct {
	ID   string    `json:"id"`
	Name string    `json:"name"`
	Host string    `json:"host"`
	Made time.Time `json:"made"`
	Seen time.Time `json:"seen"`
	AgentMay
}

func (s *Server) agentList(_ http.ResponseWriter, _ *http.Request) ([]AgentLine, error) {
	all, err := s.store.Agents()
	out := []AgentLine{}
	for _, a := range all.Agents {
		out = append(out, AgentLine{a.ID, a.Name, a.Host, a.Made, a.Seen, AgentMay{a.Daily, a.Lasting}})
	}
	slices.SortStableFunc(out, func(a, b AgentLine) int { return b.Seen.Compare(a.Seen) })
	return out, err
}

func (s *Server) agentChange(w http.ResponseWriter, r *http.Request) ([]AgentLine, error) {
	var in AgentMay
	if err := read(r, &in); err != nil {
		return nil, err
	}
	name := ""
	err := s.store.ChangeAgents(func(a *Agents) error {
		for i := range a.Agents {
			if x := &a.Agents[i]; x.ID == r.PathValue("id") {
				name, x.Daily, x.Lasting = x.Name, in.Daily, in.Lasting
				return nil
			}
		}
		return errNotThere
	})
	if err != nil {
		return nil, err
	}
	s.done(r, "change what an agent may do", name, nil)
	s.hub.tell("agents")
	return s.agentList(w, r)
}

func (s *Server) agentDrop(w http.ResponseWriter, r *http.Request) ([]AgentLine, error) {
	name := ""
	err := s.store.ChangeAgents(func(a *Agents) error {
		i := slices.IndexFunc(a.Agents, func(x Agent) bool { return x.ID == r.PathValue("id") })
		if i < 0 {
			return errNotThere
		}
		name = a.Agents[i].Name
		a.Agents = slices.Delete(a.Agents, i, i+1)
		return nil
	})
	if err != nil {
		return nil, err
	}
	s.done(r, "disconnect an agent", name, nil)
	s.hub.tell("agents")
	return s.agentList(w, r)
}
