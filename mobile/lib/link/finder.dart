import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'pairing.dart';

/// Finds a linked computer whose address has changed.
abstract class ComputerFinder {
  /// (address, port), or null if nobody answered. The certificate still has to be checked.
  Future<(String, int)?> find(String fingerprint, int port);
}

/// Asks everyone on the network.
class UdpFinder implements ComputerFinder {
  UdpFinder({this.targets = everyone, this.patience = const Duration(seconds: 2)});

  final Future<List<String>> Function() targets;
  final Duration patience;

  static const _times = 3;

  @override
  Future<(String, int)?> find(String fingerprint, int port) async {
    final name = fingerprint.substring(0, 16);
    final answer = RegExp('^deskpilot!1 $name (\\d{1,5})\$');
    final found = Completer<(String, int)?>();
    final RawDatagramSocket socket;
    try {
      socket = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
    } on SocketException {
      return null;
    }
    socket.broadcastEnabled = true;
    socket.listen((event) {
      final packet = event == RawSocketEvent.read ? socket.receive() : null;
      if (packet == null || found.isCompleted || !isLocal(packet.address.address)) return;
      final match = answer.firstMatch(utf8.decode(packet.data, allowMalformed: true));
      if (match != null) found.complete((packet.address.address, int.parse(match[1]!)));
    }, onError: (_) {}); // a network without broadcast
    final question = utf8.encode('deskpilot?1 $name');
    final where = await targets();
    void ask() {
      for (final target in where) {
        try {
          socket.send(question, InternetAddress(target), port);
        } on SocketException {
          // Another interface may still work.
        }
      }
    }

    ask();
    final again = Timer.periodic(patience ~/ _times, (_) => ask());
    try {
      return await found.future.timeout(patience, onTimeout: () => null);
    } finally {
      again.cancel();
      socket.close();
    }
  }

  /// The broadcast address, and that of each interface: a phone that is the hotspot may send the first
  /// one out on mobile data.
  static Future<List<String>> everyone() async {
    final all = {'255.255.255.255'};
    try {
      for (final interface in await NetworkInterface.list(type: InternetAddressType.IPv4)) {
        for (final address in interface.addresses.where((address) => isLocal(address.address))) {
          all.add('${address.address.substring(0, address.address.lastIndexOf('.'))}.255');
        }
      }
    } on SocketException {
      // The first one is left.
    }
    return all.toList();
  }
}
