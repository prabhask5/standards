package fakegithub

import (
	"bytes"
	"image"
	"image/color"
	"image/png"
	"strings"
	"time"
)

// AppsPage is where the invented owner's iPhone apps are installed from.
const AppsPage = "https://get.example.com"

// AppsAt has the page at another address.
func (g *GitHub) AppsAt(address string) {
	at := Owner + "/standards/standard.toml"
	g.files[at] = strings.Replace(g.files[at], AppsPage, address, 1)
}

// Looks is what the pipeline leaves of the pictures of an app at a pull request.
const Looks = `{"head": "9f1c2ab9f1c2ab9f1c2ab9f1c2ab9f1c2ab9f1c2", "compared": true, "gone": ["old-list-day.png", "old-list-night.png"], "steps": [
{"id": "waiting", "name": "A delivery that waits", "day": "changed", "night": "changed"},
{"id": "tried", "name": "Tried three times", "day": "new", "night": "new"},
{"id": "empty", "name": "Nothing to deliver", "day": "same", "night": "same"},
{"id": "list", "name": "All deliveries", "day": "same", "night": "changed"}]}`

// shots are those pictures, plain ones: the ones that changed, and what they were before.
func shots() map[string]string {
	out := map[string]string{}
	for i, name := range []string{"waiting-day", "waiting-night", "tried-day", "tried-night", "list-night", "before/waiting-day", "before/waiting-night", "before/list-night"} {
		var b bytes.Buffer
		if err := png.Encode(&b, image.NewPaletted(image.Rect(0, 0, 118, 256), color.Palette{color.RGBA{uint8(40 + i*25), 110, 140, 255}})); err != nil {
			panic(err)
		}
		out[name+".png"] = b.String()
	}
	return out
}

// Board is what that page says it has: two apps, one iPhone with both, and a pull request that can be tried.
func Board(now time.Time) M {
	ago := func(days int) int64 { return now.Add(-time.Duration(days) * 24 * time.Hour).UnixMilli() }
	in := func(days int) string {
		return now.Add(time.Duration(days) * 24 * time.Hour).UTC().Format(time.DateOnly)
	}
	return M{
		"phones": []M{{"id": "phone-1", "name": "iPhone 18 Pro", "state": "ready", "added": ago(120)}},
		"apple":  M{"trouble": nil, "membership": in(200)},
		"apps": []M{
			{"id": "harbor", "number": 1, "name": "Harbor", "repo": Owner + "/harbor", "icon": 1, "ended": false,
				"newest":  M{"version": "1.3.0", "build": 9, "at": ago(5), "ends": in(360), "size": 18_400_000, "notes": []M{{"text": "Deliveries show who took them", "pull": 38}}},
				"earlier": []M{{"version": "1.2.0", "at": ago(12)}, {"version": "1.1.0", "at": ago(30)}},
				"making":  nil, "here": []M{{"phone": "phone-1", "pull": 0, "version": "1.3.0", "build": 9, "at": ago(4), "ends": in(360)}},
				"previews": []M{{"pull": 41, "state": "open", "version": nil, "ready": false, "at": now.Add(-14 * time.Minute).UnixMilli(), "size": nil, "making": nil}}},
			{"id": "lantern", "number": 2, "name": "Lantern", "repo": Owner + "/lantern", "icon": 1, "ended": false,
				"newest":  M{"version": "1.5.0", "build": 14, "at": ago(2), "ends": in(363), "size": 21_000_000, "notes": []M{{"text": "Tap a day in the calendar to write into it", "pull": 84}, {"text": "Drafts are kept offline", "pull": 85}, {"text": "Smaller pictures", "pull": 86}}},
				"earlier": []M{{"version": "1.4.0", "at": ago(9)}, {"version": "1.3.0", "at": ago(16)}, {"version": "1.2.0", "at": ago(40)}},
				"making":  nil, "here": []M{{"phone": "phone-1", "pull": 0, "version": "1.5.0", "build": 14, "at": ago(2), "ends": in(363)}},
				"previews": []M{}},
		},
	}
}
