package main

import (
	"cmp"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strings"
)

// Whom apps are shared with, in words: for a chat (mcp_deeds.go) and for `standards iphone people` and the like
// (desk.go). What is done is what the dashboard's own pages do (people.go).

// inARow is "Harbor, Lantern and Fern".
func inARow(all []string) string {
	if len(all) < 2 {
		return strings.Join(all, "")
	}
	return strings.Join(all[:len(all)-1], ", ") + " and " + all[len(all)-1]
}

func (a *agentAsk) people() (Phones, error) {
	var x Phones
	return x, a.get("iphone", &x)
}

// personOf finds somebody by the page a link leads to, or by name.
func (a *agentAsk) personOf(p spot) (Person, error) {
	x, err := a.people()
	if err != nil {
		return Person{}, err
	}
	name := strings.TrimSpace(a.in.With.Name)
	if p.kind != "person" && name == "" {
		return Person{}, errors.New("say in `with` which name")
	}
	for _, one := range x.People {
		if p.kind == "person" && (one.ID == p.id || strings.HasSuffix(one.Link, "/get/"+p.id)) || p.kind != "person" && strings.EqualFold(one.Name, name) {
			return one, nil
		}
	}
	if p.kind == "person" {
		return Person{}, errNobody{"this person"}
	}
	return Person{}, errNobody{name}
}

type errNobody struct{ name string }

func (e errNobody) Error() string { return "nothing is shared with " + e.name }

// says is how one app stands with them.
func (p PersonApp) says() string {
	switch p.State {
	case "has", "taken":
		return p.Name + " " + p.Version
	case "old":
		return p.Name + " " + p.Version + " (" + p.Newest + " is out)"
	case "over":
		return p.Name + " " + p.Version + " (stopped opening on " + p.Ends + ")"
	case "signing":
		return p.Name + " (is being signed)"
	}
	return p.Name + " not installed"
}

func (p Person) says() string {
	how := map[string]string{
		"waiting":  "has not opened the link, which ends on " + p.Until.Format("January 2"),
		"ended":    "did not open the link within a week: it ended",
		"checking": "Apple is checking the " + p.Phone,
		"asks":     "asks for a new iPhone: " + p.New,
		"left":     "took the iPhone off again",
	}[p.State]
	out := p.Name + "  " + cmp.Or(how, p.Phone) + "  " + p.Link
	apps := []string{}
	for _, x := range p.Apps {
		apps = append(apps, x.says())
	}
	if len(apps) > 0 && p.Phone != "" {
		out += "\n     " + strings.Join(apps, ", ")
	} else if len(apps) > 0 {
		for i := range apps {
			apps[i] = p.Apps[i].Name
		}
		out += "\n     " + strings.Join(apps, ", ")
	}
	return out
}

func (x Phones) shared() string {
	b := &sheet{}
	for _, p := range x.People {
		b.say("%s", p.says())
	}
	if len(x.People) == 0 {
		b.say("Nothing is shared with anybody.")
	}
	b.say("%d of %d iPhones this year", x.Used, x.Most)
	return strings.TrimSpace(b.String())
}

// theApps are the numbers of the apps that were named.
func (a *agentAsk) theApps(names []string) ([]string, error) {
	out := []string{}
	for _, n := range names {
		if n = strings.TrimSpace(n); n == "" {
			continue
		}
		x, err := a.app(n)
		if err != nil {
			return nil, err
		}
		if !slices.Contains(out, x.ID) {
			out = append(out, x.ID)
		}
	}
	return out, nil
}

func (p Person) has() []string {
	out := []string{}
	for _, x := range p.Apps {
		out = append(out, x.ID)
	}
	return out
}

// shares is one request for somebody who is new and somebody who has apps already: those stay.
func shares(a *agentAsk, p spot) (string, string, any, error) {
	apps, err := a.theApps(a.in.With.Apps)
	if err != nil {
		return "", "", nil, err
	}
	if len(apps) == 0 {
		return needs("apps")
	}
	in := Sharing{Apps: apps, Note: a.in.With.Note}
	one, err := a.personOf(p)
	switch {
	case err == nil && one.State != "left":
		in.Apps = one.has()
		for _, id := range apps {
			if !slices.Contains(in.Apps, id) {
				in.Apps = append(in.Apps, id)
			}
		}
		in.Link = one.State == "ended"
		return http.MethodPut, "people/" + one.ID, in, nil
	case err != nil && (p.kind == "person" || !errors.As(err, new(errNobody))):
		return "", "", nil, err
	case err == nil:
		return "", "", nil, fmt.Errorf("%s took the iPhone off. See that on %s/apps first, then share anew", one.Name, a.s.address)
	}
	in.Name = &a.in.With.Name
	return post("people", in)
}

// unshares takes some apps back, or all of it.
func unshares(a *agentAsk, p spot) (string, string, any, error) {
	one, err := a.personOf(p)
	if err != nil {
		return "", "", nil, err
	}
	apps, err := a.theApps(a.in.With.Apps)
	if err != nil {
		return "", "", nil, err
	}
	for _, id := range apps {
		if !slices.Contains(one.has(), id) {
			return "", "", nil, fmt.Errorf("%s is not shared with %s", id, one.Name)
		}
	}
	stay := slices.DeleteFunc(one.has(), func(id string) bool { return slices.Contains(apps, id) })
	if len(apps) == 0 || len(stay) == 0 {
		return http.MethodDelete, "people/" + one.ID, nil, nil
	}
	return http.MethodPut, "people/" + one.ID, Sharing{Apps: stay}, nil
}

func allows(a *agentAsk, p spot) (string, string, any, error) {
	if a.in.With.On == nil {
		return needs("way: on true or false")
	}
	one, err := a.personOf(p)
	if err != nil {
		return "", "", nil, err
	}
	return post("people/"+one.ID+"/allow", Allowing{Yes: *a.in.With.On, Phone: one.NewID})
}

func (a *agentAsk) showPerson(p spot) (string, error) {
	one, err := a.personOf(p)
	if err != nil {
		return "", err
	}
	b := &sheet{}
	b.say("# Shared with %s\n", one.Name)
	b.say("%s", one.says())
	if one.Note != "" {
		b.say("On their page: %s", inQuotes(one.Note))
	}
	return b.String(), nil
}

func inQuotes(text string) string { return "“" + text + "”" }

// fromLine answers the command about people: what it did, or how it stands.
func (a *agentAsk) fromLine(do string) (string, error) {
	a.in.Link, a.in.Do = "/apps", do
	who := strings.TrimSpace(a.in.With.Name)
	switch do {
	case "people":
		x, err := a.people()
		if err != nil {
			return "", err
		}
		return x.shared(), nil
	case "link":
		one, err := a.personOf(spot{kind: "apps"})
		return one.Link, err
	case "unshare":
		one, err := a.personOf(spot{kind: "apps"})
		if err != nil {
			return "", err
		}
		apps, err := a.theApps(a.in.With.Apps)
		if err != nil {
			return "", err
		}
		if _, err = a.act(true); err != nil {
			return "", err
		}
		goes, stay := []string{}, []string{}
		for _, x := range one.Apps {
			if len(apps) == 0 || slices.Contains(apps, x.ID) {
				goes = append(goes, x.Name)
			} else {
				stay = append(stay, x.Name)
			}
		}
		if one.Phone == "" {
			if len(stay) == 0 {
				return "The link opens nothing any more.", nil
			}
			return inARow(goes) + verb(goes, " is", " are") + " not on their page any more. " + inARow(stay) + verb(stay, " stays.", " stay."), nil
		}
		out := inARow(goes) + verb(goes, " closes when "+one.Name+" next opens it online.", " close when "+one.Name+" next opens them online.")
		if len(stay) > 0 {
			out += " " + inARow(stay) + verb(stay, " stays.", " stay.")
		}
		return out, nil
	}
	if _, err := a.act(true); err != nil {
		return "", err
	}
	one, err := a.personOf(spot{kind: "apps"})
	if err != nil {
		return "", err
	}
	names := []string{}
	for _, x := range one.Apps {
		names = append(names, x.Name)
	}
	out := one.Link + "\n" + who + " can take " + inARow(names) + "."
	if one.Phone == "" {
		out += " Works on one iPhone, the first to open it."
	}
	return out, nil
}

func verb(of []string, one, more string) string {
	if len(of) == 1 {
		return one
	}
	return more
}
