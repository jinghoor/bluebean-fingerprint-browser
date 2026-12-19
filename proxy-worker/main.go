// SPDX-License-Identifier: GPL-3.0-or-later
// BlueBean's loopback TCP relay. Configuration is a single JSON object on stdin.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/netip"
	"os"
	"slices"
	"strconv"
	"time"

	"github.com/metacubex/mihomo/adapter"
	C "github.com/metacubex/mihomo/constant"
	"github.com/metacubex/mihomo/transport/socks5"
)

type configuration struct {
	Port    int
	Transit map[string]any
	Landing map[string]any
}

type routeDialer struct {
	transit C.Proxy
}

func (d routeDialer) DialContext(ctx context.Context, network, address string) (net.Conn, error) {
	if network != "tcp" {
		return nil, errors.New("only TCP is supported")
	}
	var conn net.Conn
	var err error
	if d.transit == nil {
		conn, err = (&net.Dialer{}).DialContext(ctx, network, address)
	} else {
		target := &C.Metadata{NetWork: C.TCP}
		if err := target.SetRemoteAddress(address); err != nil {
			return nil, err
		}
		conn, err = d.transit.DialContextWithDialer(ctx, routeDialer{}, target)
	}
	if err == nil {
		if deadline, ok := ctx.Deadline(); ok {
			err = conn.SetDeadline(deadline)
			if err != nil {
				conn.Close()
			}
		}
	}
	return conn, err
}

func (routeDialer) ListenPacket(context.Context, string, string, netip.AddrPort) (net.PacketConn, error) {
	return nil, errors.New("UDP is disabled")
}

func readTarget(client net.Conn) (*C.Metadata, error) {
	var header [4]byte
	if _, err := io.ReadFull(client, header[:2]); err != nil {
		return nil, err
	}
	methods := make([]byte, header[1])
	if _, err := io.ReadFull(client, methods); err != nil {
		return nil, err
	}
	if header[0] != 5 || !slices.Contains(methods, byte(0)) {
		client.Write([]byte{5, 255})
		return nil, errors.New("invalid SOCKS authentication methods")
	}
	if _, err := client.Write([]byte{5, 0}); err != nil {
		return nil, err
	}
	if _, err := io.ReadFull(client, header[:3]); err != nil {
		return nil, err
	}
	if header[0] != 5 || header[1] != 1 || header[2] != 0 {
		reply(client, 7)
		return nil, errors.New("only SOCKS5 CONNECT is supported")
	}
	address, err := socks5.ReadAddr(client, make([]byte, socks5.MaxAddrLen))
	if err != nil {
		reply(client, 8)
		return nil, err
	}
	target := &C.Metadata{NetWork: C.TCP}
	if err := target.SetRemoteAddress(address.String()); err != nil || target.DstPort == 0 || !target.Valid() {
		reply(client, 8)
		return nil, errors.New("invalid SOCKS5 destination")
	}
	return target, nil
}

func reply(client net.Conn, status byte) error {
	_, err := client.Write([]byte{5, status, 0, 1, 0, 0, 0, 0, 0, 0})
	return err
}

func relay(client net.Conn, outbound C.Proxy, dialer routeDialer) {
	defer client.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 12*time.Second)
	defer cancel()
	deadline, _ := ctx.Deadline()
	client.SetDeadline(deadline)
	target, err := readTarget(client)
	if err != nil {
		return
	}
	upstream, err := outbound.DialContextWithDialer(ctx, dialer, target)
	if err != nil {
		reply(client, 4)
		return
	}
	defer upstream.Close()
	if reply(client, 0) != nil {
		return
	}
	client.SetDeadline(time.Time{})
	upstream.SetDeadline(time.Time{})
	done := make(chan struct{})
	go func() {
		io.Copy(upstream, client)
		if conn, ok := upstream.(interface{ CloseWrite() error }); ok {
			conn.CloseWrite()
		} else {
			upstream.Close()
		}
		close(done)
	}()
	io.Copy(client, upstream)
	client.Close()
	upstream.Close()
	<-done
}

func parseNode(node map[string]any, allowed []string) (C.Proxy, error) {
	kind, _ := node["type"].(string)
	if !slices.Contains(allowed, kind) {
		return nil, errors.New("unsupported protocol")
	}
	for _, key := range []string{"dialer-proxy", "skip-cert-verify", "smux"} {
		delete(node, key)
	}
	node["udp"] = false
	proxy, err := adapter.ParseProxy(node)
	if err != nil {
		// Library errors may include fields supplied by the subscription.
		return nil, fmt.Errorf("unsupported %s parameters", kind)
	}
	return proxy, nil
}

func run() error {
	var config configuration
	if err := json.NewDecoder(io.LimitReader(os.Stdin, 64<<10)).Decode(&config); err != nil {
		return errors.New("invalid relay configuration")
	}
	if config.Port < 1 || config.Port > 65535 {
		return errors.New("invalid loopback port")
	}
	transit, err := parseNode(config.Transit, []string{"ss", "ssr", "vmess", "vless", "trojan", "socks5", "http"})
	if err != nil {
		return err
	}
	outbound, dialer := transit, routeDialer{}
	if config.Landing != nil {
		outbound, err = parseNode(config.Landing, []string{"socks5", "http"})
		if err != nil {
			return err
		}
		dialer.transit = transit
	}
	listener, err := net.Listen("tcp4", "127.0.0.1:"+strconv.Itoa(config.Port))
	if err != nil {
		return err
	}
	defer listener.Close()
	go func() {
		io.Copy(io.Discard, os.Stdin)
		listener.Close()
	}()
	active := make(chan struct{}, 256)
	for {
		conn, err := listener.Accept()
		if errors.Is(err, net.ErrClosed) {
			return nil
		}
		if err != nil {
			return err
		}
		select {
		case active <- struct{}{}:
			go func() {
				defer func() { <-active }()
				relay(conn, outbound, dialer)
			}()
		default:
			conn.Close()
		}
	}
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
