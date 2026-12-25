// Command consumer evaluates synthetic PAO 0.2 fixtures from standard input.
// It has no transport, system clock, delivery side effects or answer key.
package main

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"regexp"
	"time"
)

const (
	maxInteger = 1<<53 - 1
	maxLease   = 7 * 86400
)

var caseID = regexp.MustCompile("^[A-Za-z0-9_.-]{1,64}$")

type watch struct {
	Merchant, SKU, Currency string
	Ceiling, TTL            int64
}
type scenario struct {
	ID       string
	Approved *bool
	Kind     string
	Steps    [][]json.RawMessage
}
type suite struct {
	Profile, Clock string
	Watch          watch
	Cases          []scenario
}

type quote struct {
	sku, currency string
	stock         bool
	total, end    int64
	revision      int
}
type hint struct {
	revision int
	sent     int64
}
type state struct {
	watch   watch
	active  bool
	start   int64 // Unix seconds at the fixture clock
	now     int64 // elapsed seconds since the fixture clock
	current quote
	queued  []hint
	seen    int
	inbox   []int
}

func (s *state) drain() {
	for _, h := range s.queued {
		if !s.active || len(s.inbox) != 0 || s.now >= s.watch.TTL {
			break
		}
		if s.now-h.sent >= 300 || h.revision <= s.seen {
			continue
		}
		// Every hint resolves against the latest quote for the watched SKU.
		q := s.current
		if q.sku != s.watch.SKU || q.revision < h.revision {
			continue
		}
		// A valid newer observation advances the revision even if the offer
		// is unavailable, denominated in another currency or over budget.
		s.seen = q.revision
		if q.end > s.now && q.stock && q.currency == s.watch.Currency && q.total <= s.watch.Ceiling {
			s.inbox = append(s.inbox, q.revision)
		}
	}
	s.queued = nil
}

func (s *state) apply(step []json.RawMessage, revision int) error {
	var action string
	if len(step) == 0 || json.Unmarshal(step[0], &action) != nil {
		return errors.New("missing step name")
	}
	if action == "flush" || action == "revoke" {
		if len(step) != 1 {
			return errors.New("unexpected step argument")
		}
		if action == "flush" {
			s.drain()
		} else {
			s.active = false
		}
		return nil
	}
	var n int64
	if len(step) != 2 || string(step[1]) == "null" || json.Unmarshal(step[1], &n) != nil {
		return errors.New("expected one integer argument")
	}
	if action == "advance" {
		if n < 0 || n > maxInteger-s.start-s.now-600 {
			return errors.New("invalid clock step")
		}
		s.now += n
		return nil
	}
	if n < 1 || n > maxInteger {
		return errors.New("invalid offer total")
	}
	q := quote{
		sku: s.watch.SKU, currency: s.watch.Currency, stock: true,
		total: n, end: s.now + 600, revision: revision,
	}
	switch action {
	case "price", "restock", "queue":
	case "sibling":
		q.sku = "S"
	case "sold":
		q.stock = false
	case "expired":
		q.end = s.now
	case "usd":
		q.currency = "USD"
	default:
		return fmt.Errorf("unknown step %q", action)
	}
	if q.sku == s.watch.SKU {
		s.current = q
		s.queued = append(s.queued, hint{q.revision, s.now})
	}
	if action != "queue" {
		s.drain()
	}
	return nil
}

// The decision has no access to case identifiers.
func evaluate(w watch, start int64, approved bool, kind string, steps [][]json.RawMessage) ([]int, error) {
	if kind != "price" && kind != "restock" {
		return nil, errors.New("unknown watch kind")
	}
	baseline := quote{
		sku: w.SKU, currency: w.Currency, stock: kind != "restock",
		total: 1_000_000, end: 600, revision: 1,
	}
	if kind == "price" && w.Ceiling >= baseline.total {
		return nil, errors.New("price watch would already qualify")
	}
	s := state{
		watch: w, start: start, active: approved, current: baseline,
		seen: baseline.revision, inbox: []int{},
	}
	for i, step := range steps {
		if err := s.apply(step, i+2); err != nil {
			return nil, fmt.Errorf("step %d: %w", i, err)
		}
	}
	s.drain()
	return s.inbox, nil
}

func run(revisions bool) error {
	var input suite
	decoder := json.NewDecoder(os.Stdin)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&input); err != nil {
		return err
	}
	if decoder.Decode(new(any)) != io.EOF {
		return errors.New("unexpected extra input")
	}
	w := input.Watch
	if input.Profile != "pao-offer-watch/0.2" || w.Merchant != "demo" ||
		w.SKU != "Q" || w.Currency != "KRW" || w.TTL <= 0 || w.TTL > maxLease ||
		w.Ceiling <= 0 || w.Ceiling > maxInteger || len(input.Cases) == 0 {
		return errors.New("unsupported fixture")
	}
	start, err := time.Parse(time.RFC3339, input.Clock)
	if err != nil || start.Unix() < 0 || start.UTC().Format(time.RFC3339) != input.Clock {
		return errors.New("expected a UTC clock in whole seconds")
	}
	results := make(map[string]any, len(input.Cases))
	for _, c := range input.Cases {
		if _, dup := results[c.ID]; dup || !caseID.MatchString(c.ID) || c.ID == "." || c.ID == ".." {
			return errors.New("invalid or duplicate fixture ID")
		}
		if c.Approved == nil || c.Steps == nil {
			return fmt.Errorf("case %q: missing approval or steps", c.ID)
		}
		receipts, err := evaluate(w, start.Unix(), *c.Approved, c.Kind, c.Steps)
		if err != nil {
			return fmt.Errorf("case %q: %w", c.ID, err)
		}
		if revisions {
			results[c.ID] = receipts
		} else {
			results[c.ID] = len(receipts)
		}
	}
	return json.NewEncoder(os.Stdout).Encode(results)
}

func main() {
	revisions := flag.Bool("revisions", false, "report receipt revision arrays instead of counts")
	flag.Parse()
	if flag.NArg() != 0 {
		flag.Usage()
		os.Exit(2)
	}
	if err := run(*revisions); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
