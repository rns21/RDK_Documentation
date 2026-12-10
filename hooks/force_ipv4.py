import socket

# Some networks silently drop IPv6 traffic; Python then waits for every IPv6
# address to time out before trying IPv4, making each remote include take minutes.
_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_only(host, port, family=0, *args, **kwargs):
    return _orig_getaddrinfo(host, port, socket.AF_INET, *args, **kwargs)


socket.getaddrinfo = _ipv4_only
