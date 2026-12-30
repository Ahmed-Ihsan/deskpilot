import 'dart:io';

/// What the QR code of a computer says.
class PairLink {
  const PairLink(this.addresses, this.port, this.fingerprint, this.code);

  /// Where the computer may be reached, best first.
  final List<String> addresses;
  final int port;

  /// SHA-256 of its certificate, in hex.
  final String fingerprint;

  /// Links one phone once.
  final String code;

  static final _hex = RegExp(r'^[0-9a-f]{64}$');

  /// Null for anything else that a camera or the clipboard may hold.
  static PairLink? parse(String text) {
    final Map<String, String> parts;
    try {
      final uri = Uri.parse(text.trim());
      if (uri.scheme != 'deskpilot' || uri.host != 'pair') return null;
      parts = uri.queryParameters;
    } on FormatException {
      return null;
    } on ArgumentError {
      return null; // a broken %-escape
    }
    final addresses = (parts['a'] ?? '').split(',');
    final port = int.tryParse(parts['p'] ?? '') ?? 0;
    final fingerprint = parts['f'] ?? '';
    final code = parts['c'] ?? '';
    if (parts['v'] != '1' || port < 1 || port > 65535 || !_hex.hasMatch(fingerprint) || code.isEmpty) return null;
    if (!addresses.every(isLocal)) return null;
    return PairLink(addresses, port, fingerprint, code);
  }
}

/// Whether this is an IPv4 address of a local network. Nothing else is ever connected to.
bool isLocal(String address) {
  final parsed = InternetAddress.tryParse(address);
  if (parsed == null || parsed.type != InternetAddressType.IPv4) return false;
  final [a, b, _, _] = parsed.rawAddress;
  return a == 10 || a == 127 || (a == 172 && b >= 16 && b < 32) || (a == 192 && b == 168) || (a == 169 && b == 254);
}
