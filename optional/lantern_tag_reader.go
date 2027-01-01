//go:build ignore

// Isolated adapter for BlogWatcher's scanner, not a modified copy of its code.
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/Hyaxia/blogwatcher/internal/model"
	"github.com/Hyaxia/blogwatcher/internal/scanner"
	"github.com/Hyaxia/blogwatcher/internal/storage"
	"github.com/PuerkitoBio/goquery"
)

const root = "https://shop.invalid"
const product = "/product/LOC01"
const selector = `p.ow-delivery > span.ow-shipping[data-sku="LOC01"]`

type Edition struct{ Page, Feed, Delivery string }
type Work struct {
	Runs     map[string][]Edition
	Controls map[string]string
}
type Transport struct {
	edition  Edition
	Requests []string
	Bytes    int
}
type Row struct {
	Requests     []string
	Bytes        int
	Source       string
	Found, Added int
	Stored       [][2]string
	Amount       string
}

func must(err error) {
	if err != nil {
		panic(err)
	}
}
func (t *Transport) RoundTrip(r *http.Request) (*http.Response, error) {
	if r.Method != "GET" || r.URL.Host != "shop.invalid" || r.URL.Scheme != "https" {
		panic("unexpected request")
	}
	path := r.URL.RequestURI()
	t.Requests = append(t.Requests, path)
	code := 404
	content := "text/plain"
	body := ""
	if path == product {
		code = 200
		content = "text/html"
		body = t.edition.Page
	}
	if path == "/feed" && t.edition.Feed != "" {
		code = 200
		content = "application/rss+xml"
		body = t.edition.Feed
	}
	if path == "/delivery.xml" && t.edition.Delivery != "" {
		code = 200
		content = "application/rss+xml"
		body = t.edition.Delivery
	}
	t.Bytes += len(body)
	return &http.Response{StatusCode: code, Header: http.Header{"Content-Type": []string{content}}, Body: io.NopCloser(strings.NewReader(body)), Request: r}, nil
}

var won = regexp.MustCompile("^(0|[1-9][0-9]{0,11})$")

func displayed(amount string) string {
	if amount == "0" {
		return "무료"
	}
	s := amount
	for pos := len(amount) - 3; pos > 0; pos -= 3 {
		s = s[:pos] + "," + s[pos:]
	}
	return s + "원"
}

// Explicit, separate companion for the local single-item profile.
// It has no browser, clock, customer identity, or authoritative checkout.
func read(page string) string {
	doc, err := goquery.NewDocumentFromReader(strings.NewReader(page))
	must(err)
	q := doc.Find(selector)
	if q.Length() != 1 {
		return "hold"
	}
	invisible := `[hidden], [aria-hidden="true"], [style], template, noscript`
	if q.Is(invisible) || q.ParentsFiltered(invisible).Length() != 0 || q.Children().Length() != 0 {
		return "hold"
	}
	fee, found := q.Attr("data-krw")
	if !found || !won.MatchString(fee) || q.Text() != displayed(fee) {
		return "hold"
	}
	parent := q.Parent()
	if parent.Children().Length() != 1 {
		return "hold"
	}
	label := "국내 일반 배송 · 비회원 한 개 기준 · "
	if parent.Text() != label+q.Text() {
		raw := strings.TrimSuffix(strings.TrimPrefix(parent.Text(), label), "원 이상 주문 시 무료")
		threshold := strings.ReplaceAll(raw, ",", "")
		if fee != "0" || !won.MatchString(threshold) || threshold == "0" || parent.Text() != label+displayed(threshold)+" 이상 주문 시 무료" {
			return "hold"
		}
		unit := doc.Find("span.ow-unit")
		amount, _ := unit.Attr("data-krw")
		if unit.Length() != 1 || !won.MatchString(amount) || unit.Text() != displayed(amount) || unit.Is(invisible) || unit.ParentsFiltered(invisible).Length() > 0 {
			return "hold"
		}
		n, err := strconv.ParseInt(amount, 10, 64)
		minimum, conversion := strconv.ParseInt(threshold, 10, 64)
		if err != nil || conversion != nil || n < minimum {
			return "hold"
		}
	}
	return fee
}

func run(name string, series []Edition) []Row {
	if !regexp.MustCompile("^[a-z_]+$").MatchString(name) {
		panic("invalid case")
	}
	path := name + ".db"
	db, err := storage.OpenDatabase(path)
	must(err)
	watch := model.Blog{Name: name, URL: root + product, ScrapeSelector: selector}
	if strings.HasPrefix(name, "direct") {
		watch.FeedURL = root + "/delivery.xml"
	}
	_, err = db.AddBlog(watch)
	must(err)
	must(db.Close())
	rows := []Row{}
	for _, version := range series {
		t := &Transport{edition: version}
		http.DefaultTransport = t
		db, err = storage.OpenDatabase(path)
		must(err)
		result, err := scanner.ScanBlogByName(db, name)
		must(err)
		if result == nil || result.Error != "" {
			panic(fmt.Sprint(result))
		}
		must(db.Close())
		db, err = storage.OpenDatabase(path)
		must(err)
		articles, err := db.ListArticles(false, nil)
		must(err)
		history := [][2]string{}
		for _, a := range articles {
			history = append(history, [2]string{a.URL, a.Title})
		}
		sort.Slice(history, func(i, j int) bool { return history[i][0] < history[j][0] })
		must(db.Close())
		rows = append(rows, Row{t.Requests, t.Bytes, result.Source, result.TotalFound, result.NewArticles, history, read(version.Page)})
	}
	return rows
}

func main() {
	var data Work
	must(json.NewDecoder(os.Stdin).Decode(&data))
	runs := map[string][]Row{}
	for k, v := range data.Runs {
		runs[k] = run(k, v)
	}
	controls := map[string]string{}
	for k, page := range data.Controls {
		controls[k] = read(page)
	}
	must(json.NewEncoder(os.Stdout).Encode(map[string]any{"runs": runs, "controls": controls}))
}
