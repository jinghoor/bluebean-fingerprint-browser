# BlueBean TCP proxy worker

This GPL-3.0-or-later component uses the Mihomo project's GPL protocol adapters. BlueBean supplies one transit node and an optional landing proxy over stdin. The worker listens on IPv4 loopback and handles SOCKS5 TCP CONNECT. Closing stdin stops the worker.

Build with Go 1.23 or later from this directory.

```powershell
go build -trimpath -o ../build/BlueBeanProxy.exe .
```

The installer includes this source and its dependency sources under `licenses/BlueBeanProxy-source.zip`. Build from the extracted archive with `go build -mod=vendor -trimpath .`.
