//go:build ignore

// Only in-process socket pairs. Both sides use Go's HTTP state machines.
package main

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/json"
	"io"
	"math/big"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
)

const host = "shop.invalid"

type call struct {
	Path, Kind, Post, Tag string
	Size                  int
}
type scenario struct {
	Breaks                      []int
	Name                        string
	Calls                       []call
	Secure, H2, Fresh, Validate bool
}
type report struct {
	Name                                                      string
	Calls, Sockets, Hits, Up, Down, RequestBody, ResponseBody int
}

func need(ok bool) {
	if !ok {
		panic("unexpected wire replay")
	}
}
func check(e error) {
	if e != nil {
		panic(e)
	}
}

type counter struct {
	net.Conn
	sent, received atomic.Int64
}

func (c *counter) Write(p []byte) (int, error) {
	n, e := c.Conn.Write(p)
	c.sent.Add(int64(n))
	return n, e
}
func (c *counter) Read(p []byte) (int, error) {
	n, e := c.Conn.Read(p)
	c.received.Add(int64(n))
	return n, e
}

type local struct {
	incoming chan net.Conn
	done     chan struct{}
	once     sync.Once
}

func (l *local) Addr() net.Addr { return &net.UnixAddr{Name: "local", Net: "unix"} }
func (l *local) Close() error   { l.once.Do(func() { close(l.done) }); return nil }
func (l *local) Accept() (net.Conn, error) {
	select {
	case c := <-l.incoming:
		return c, nil
	case <-l.done:
		return nil, net.ErrClosed
	}
}

// Both endpoints are anonymous AF_UNIX sockets. No name or address lookup.
type endpoint struct{ *os.File }

// Preserve the net.Error timeout contract for HTTP/1.1 background reads.
func (e endpoint) Read(p []byte) (int, error) {
	n, err := e.File.Read(p)
	if wrapped, ok := err.(*os.PathError); ok {
		err = wrapped.Err
	}
	return n, err
}

func (endpoint) LocalAddr() net.Addr  { return &net.UnixAddr{Name: "local", Net: "unix"} }
func (endpoint) RemoteAddr() net.Addr { return &net.UnixAddr{Name: "peer", Net: "unix"} }
func socket(n int) net.Conn {
	check(syscall.SetNonblock(n, true))
	return endpoint{os.NewFile(uintptr(n), "wire")}
}

func certs() (tls.Certificate, *x509.CertPool) {
	pub, priv, e := ed25519.GenerateKey(rand.Reader)
	check(e)
	tmpl := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: host}, NotBefore: time.Unix(1577836800, 0), NotAfter: time.Unix(4102444800, 0), DNSNames: []string{host}, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}}
	der, e := x509.CreateCertificate(rand.Reader, tmpl, tmpl, pub, priv)
	check(e)
	cert, e := x509.ParseCertificate(der)
	check(e)
	roots := x509.NewCertPool()
	roots.AddCert(cert)
	return tls.Certificate{Certificate: [][]byte{der}, PrivateKey: priv}, roots
}

func run(s scenario, cert tls.Certificate, roots *x509.CertPool) report {
	out := report{Name: s.Name}
	v := 1
	if s.H2 {
		v = 2
	}
	scheme := "http"
	if s.Secure {
		scheme = "https"
	}
	p := &http.Protocols{}
	p.SetHTTP1(!s.H2)
	p.SetHTTP2(s.H2 && s.Secure)
	p.SetUnencryptedHTTP2(s.H2 && !s.Secure)
	l := &local{incoming: make(chan net.Conn), done: make(chan struct{})}
	var idx atomic.Int32
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		i := int(idx.Add(1)) - 1
		q := s.Calls[i]
		need(r.Host == host && r.ProtoMajor == v && r.URL.RequestURI() == q.Path)
		post, e := io.ReadAll(r.Body)
		check(e)
		need(string(post) == q.Post)
		h := w.Header()
		h.Set("Date", "Mon, 28 Dec 2026 00:00:00 GMT")
		h.Set("Vary", "Accept-Encoding")
		if q.Kind == "cart" {
			h.Set("Cache-Control", "private, no-store")
			h.Set("Nonce", "local00001")
		} else {
			h.Set("Cache-Control", "no-cache")
		}
		if s.Validate && q.Tag != "" {
			h.Set("ETag", q.Tag)
			if r.Header.Get("If-None-Match") == q.Tag {
				w.WriteHeader(304)
				return
			}
		}
		if q.Kind == "html" {
			h.Set("Content-Type", "text/html; charset=UTF-8")
		} else {
			h.Set("Content-Type", "application/json; charset=UTF-8")
		}
		h.Set("Content-Encoding", "gzip")
		h.Set("Content-Length", strconv.Itoa(q.Size))
		n, e := w.Write(make([]byte, q.Size))
		check(e)
		need(n == q.Size)
	})
	server := &http.Server{Handler: handler, Protocols: p, TLSConfig: &tls.Config{Certificates: []tls.Certificate{cert}, MinVersion: tls.VersionTLS13, MaxVersion: tls.VersionTLS13, SessionTicketsDisabled: true, DynamicRecordSizingDisabled: true}}
	stopped := make(chan struct{})
	go func() {
		defer close(stopped)
		var err error
		if s.Secure {
			err = server.ServeTLS(l, "", "")
		} else {
			err = server.Serve(l)
		}
		need(err == http.ErrServerClosed)
	}()
	var mu sync.Mutex
	var sock *counter
	dial := func(ctx context.Context, network, address string) (net.Conn, error) {
		need(strings.HasPrefix(address, host+":"))
		pair, e := syscall.Socketpair(syscall.AF_UNIX, syscall.SOCK_STREAM, 0)
		check(e)
		c := &counter{Conn: socket(pair[0])}
		mu.Lock()
		out.Sockets++
		sock = c
		mu.Unlock()
		l.incoming <- socket(pair[1])
		return c, nil
	}
	tr := &http.Transport{DialContext: dial, Protocols: p, DisableCompression: true, MaxConnsPerHost: 1, TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS13, MaxVersion: tls.VersionTLS13, RootCAs: roots, DynamicRecordSizingDisabled: true}}
	client := &http.Client{Transport: tr, Timeout: 10 * time.Second}
	cache := map[string]string{}
	ends := map[int]bool{}
	for _, index := range s.Breaks {
		ends[index] = true
	}
	for i, q := range s.Calls {
		method := "GET"
		if q.Post != "" {
			method = "POST"
		}
		req, e := http.NewRequest(method, scheme+"://"+host+q.Path, strings.NewReader(q.Post))
		check(e)
		req.Header.Set("User-Agent", "OfferWatch/1.0")
		req.Header.Set("Accept-Encoding", "gzip")
		if q.Post != "" {
			req.Header.Set("Content-Type", "application/json")
			req.Header.Set("Nonce", "local00001")
		}
		known := cache[q.Path]
		if known != "" {
			req.Header.Set("If-None-Match", known)
		}
		resp, e := client.Do(req)
		check(e)
		need(resp.ProtoMajor == v && resp.Uncompressed == false)
		if s.Secure {
			need(resp.TLS.Version == tls.VersionTLS13 && !resp.TLS.DidResume)
		}
		body, e := io.ReadAll(resp.Body)
		check(e)
		check(resp.Body.Close())
		if s.Validate && q.Tag != "" {
			need(resp.Header.Get("ETag") == q.Tag)
			cache[q.Path] = q.Tag
		}
		if known != "" && known == q.Tag {
			need(resp.StatusCode == 304 && len(body) == 0)
			out.Hits++
		} else {
			need(resp.StatusCode == 200 && len(body) == q.Size && bytes.Count(body, []byte{0}) == q.Size)
		}
		out.Calls++
		out.RequestBody += len(q.Post)
		out.ResponseBody += len(body)
		if s.Fresh || ends[i] || i == len(s.Calls)-1 {
			mu.Lock()
			out.Up += int(sock.sent.Load())
			out.Down += int(sock.received.Load())
			mu.Unlock()
			tr.CloseIdleConnections()
			if i+1 < len(s.Calls) {
				tr = tr.Clone()
				client.Transport = tr
			}
		}
	}
	check(server.Close())
	<-stopped
	need(int(idx.Load()) == out.Calls)
	need((s.Fresh && out.Sockets == out.Calls) || (!s.Fresh && out.Sockets == 1+len(ends)))
	return out
}

func main() {
	var jobs []scenario
	check(json.NewDecoder(os.Stdin).Decode(&jobs))
	c, roots := certs()
	results := []report{}
	for _, job := range jobs {
		results = append(results, run(job, c, roots))
	}
	need(len(results) > 0)
	check(json.NewEncoder(os.Stdout).Encode(results))
}
