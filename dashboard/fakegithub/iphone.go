package fakegithub

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"image"
	"image/color"
	"image/png"
	"strings"
	"time"
)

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

// Shelf is what the dashboard keeps of the invented owner's iPhone apps (apps.json): two apps, one iPhone with both, and
// a pull request that can be tried. The files themselves are nowhere.
func Shelf(now time.Time) M {
	ago := func(days int) int64 { return now.Add(-time.Duration(days) * 24 * time.Hour).UnixMilli() }
	in := func(days int) string {
		return now.Add(time.Duration(days) * 24 * time.Hour).UTC().Format(time.DateOnly)
	}
	version := func(app, version string, build, days int, size int, notes ...M) M {
		return M{"version": version, "build": build, "commit": "c" + strings.ReplaceAll(version, ".", ""), "at": ago(days), "ends": in(365 - days), "notes": notes, "bundle": "com.example." + app, "phones": []string{"phone-1"},
			"file": M{"name": "FAKE-" + app + "-" + version, "size": size, "sha": "FAKE"}}
	}
	return M{
		"phones": []M{{"id": "phone-1", "udid": "00008150-00FA0E0000000001", "model": "iPhone19,2", "name": "iPhone 18 Pro", "ios": "27.2", "state": "ready", "added": ago(120), "seen": ago(2)}},
		"apple":  M{"membership": in(200)},
		"keys":   M{sum(AppKey("harbor")): M{"app": "harbor"}, sum(AppKey("lantern")): M{"app": "lantern"}},
		"apps": []M{
			{"id": "harbor", "number": 1, "repo": Owner + "/harbor", "repo_id": "801", "name": "Harbor", "icon": 1, "builds": 9, "making": M{}, "ends": M{"9": in(360), "8": in(353)},
				"built":    []M{{"pull": 41, "commit": "4141", "title": "Deliveries that could not be made", "notes": []M{}, "at": now.Add(-14 * time.Minute).UnixMilli(), "file": M{"name": "FAKE-harbor-41", "size": 17_000_000, "sha": "FAKE"}}},
				"versions": []M{version("harbor", "1.1.0", 6, 30, 17_000_000), version("harbor", "1.2.0", 8, 12, 18_000_000), version("harbor", "1.3.0", 9, 5, 18_400_000, M{"text": "Deliveries show who took them", "pull": 38})},
				"previews": []M{{"pull": 41, "title": "Deliveries that could not be made", "notes": []M{}, "commit": "4141", "at": now.Add(-14 * time.Minute).UnixMilli(), "state": "open", "file": M{}}},
				"here":     []M{{"phone": "phone-1", "version": "1.3.0", "build": 9, "at": ago(4)}}, "wanted": []M{}},
			{"id": "lantern", "number": 2, "repo": Owner + "/lantern", "repo_id": "802", "name": "Lantern", "icon": 1, "builds": 14, "making": M{}, "ends": M{"14": in(363), "12": in(356)},
				"built": []M{}, "previews": []M{},
				"versions": []M{version("lantern", "1.2.0", 7, 40, 19_000_000), version("lantern", "1.3.0", 10, 16, 20_000_000), version("lantern", "1.4.0", 12, 9, 20_500_000),
					version("lantern", "1.5.0", 14, 2, 21_000_000, M{"text": "Tap a day in the calendar to write into it", "pull": 84}, M{"text": "Drafts are kept offline", "pull": 85}, M{"text": "Smaller pictures", "pull": 86})},
				"here": []M{{"phone": "phone-1", "version": "1.5.0", "build": 14, "at": ago(2)}}, "wanted": []M{}},
		},
	}
}

// AppKey is what was signed into one of those apps, with which it asks for what is new.
func AppKey(app string) string { return "FAKE-key-signed-into-" + app }

func sum(text string) string {
	of := sha256.Sum256([]byte(text))
	return hex.EncodeToString(of[:])
}

// Icon is an app's: a square of one colour.
func Icon(n int) []byte {
	var b bytes.Buffer
	if err := png.Encode(&b, image.NewPaletted(image.Rect(0, 0, 90, 90), color.Palette{color.RGBA{uint8(200 - n*90), 120, uint8(60 + n*90), 255}})); err != nil {
		panic(err)
	}
	return b.Bytes()
}

// SignsApps is GitHub's word for a run of standards' that signs, for the dashboard; `issuer` is this GitHub's address.
func SignsApps(issuer string) string {
	return Sign(M{"iss": issuer + "/_services/token", "aud": "standards-dashboard", "exp": time.Now().Add(time.Hour).Unix(), "repository": Owner + "/standards", "repository_id": "800",
		"run_id": "1", "job_workflow_ref": Owner + "/standards/.github/workflows/iphone.yml@refs/heads/main"})
}
