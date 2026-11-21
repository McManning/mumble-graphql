
import ipaddress


def address_tuple_to_ipv6(address):
    """Convert an address tuple to an IPv6Address object"""
    groups = ['{:02X}{:02X}'.format(address[i], address[i+1])
              for i in range(0, 16, 2)]
    long_form = ':'.join(groups)

    return ipaddress.IPv6Address(long_form)


def format_client_version(legacy: int, version2: int) -> str:
    """Format a Mumble client version as `major.minor.patch`.

    `version2` is the newer encoding (major << 48 | minor << 32 | patch << 16)
    and is preferred when set. `legacy` packs major << 16 | minor << 8 | patch,
    which caps each component at 255. Returns "" if neither is known.
    See https://github.com/mumble-voip/mumble/issues/5827
    """
    if version2:
        major = (version2 >> 48) & 0xFFFF
        minor = (version2 >> 32) & 0xFFFF
        patch = (version2 >> 16) & 0xFFFF
    elif legacy:
        major = (legacy >> 16) & 0xFFFF
        minor = (legacy >> 8) & 0xFF
        patch = legacy & 0xFF
    else:
        return ""

    return f"{major}.{minor}.{patch}"
