import 'package:material_ui/material_ui.dart';

import '../chat/chat.dart';
import '../chat/recorder.dart';
import 'answer.dart';
import 'composer.dart';
import 'theme.dart';
import 'words.dart';

/// The chat with the linked computer.
class ChatPage extends StatelessWidget {
  const ChatPage({
    super.key,
    required this.chat,
    required this.words,
    required this.recorder,
    required this.pickPhoto,
  });

  final Chat chat;
  final Words words;
  final Recorder recorder;
  final PickPhoto pickPhoto;

  @override
  Widget build(BuildContext context) => SafeArea(
        // Messages belong to the inner scaffold: at the bottom of the screen they would cover the composer.
        child: ScaffoldMessenger(
          child: Column(
            children: [
              _header(context),
              Expanded(
                child: Scaffold(
                  backgroundColor: Colors.transparent,
                  resizeToAvoidBottomInset: false, // the outer one does
                  body: chat.exchanges.isEmpty ? _empty() : _list(),
                ),
              ),
              Composer(chat: chat, words: words, recorder: recorder, pickPhoto: pickPhoto),
            ],
          ),
        ),
      );

  Widget _header(BuildContext context) {
    final (color, state) = switch (chat.state) {
      ChatState.asking => (Sky.accent, 'asking'),
      ChatState.notFound => (Sky.red, 'not_found'),
      ChatState.ready => (Sky.green, 'ready'),
      _ => (Sky.amber, 'searching'),
    };
    return Padding(
      padding: const EdgeInsetsDirectional.fromSTEB(20, 6, 6, 2),
      child: Row(
        children: [
          Icon(Icons.circle, size: 10, color: color),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  chat.computerName.isEmpty ? 'DeskPilot' : chat.computerName,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontFamily: Sky.display, fontSize: 18, fontWeight: FontWeight.w600),
                ),
                Text(words(state), style: const TextStyle(color: Sky.muted, fontSize: 12)),
              ],
            ),
          ),
          PopupMenuButton<String>(
            tooltip: words('more'),
            onSelected: (choice) => choice == 'new_chat' ? chat.newChat() : _askToUnlink(context),
            itemBuilder: (_) => [
              for (final key in const ['new_chat', 'unlink']) PopupMenuItem(value: key, child: Text(words(key))),
            ],
          ),
        ],
      ),
    );
  }

  Future<void> _askToUnlink(BuildContext context) async {
    final sure = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(words('unlink')),
        content: Text(words('unlink_sure')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(words('cancel'))),
          TextButton(onPressed: () => Navigator.pop(context, true), child: Text(words('unlink'))),
        ],
      ),
    );
    if (sure ?? false) await chat.unlink();
  }

  Widget _notFound() => Container(
        margin: const EdgeInsets.only(top: 20),
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 6),
        decoration: BoxDecoration(color: Sky.panel, borderRadius: BorderRadius.circular(16)),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(words('not_found_long')),
            TextButton(onPressed: chat.search, child: Text(words('search_again'))),
          ],
        ),
      );

  Widget _empty() => Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(32),
          child: Column(
            children: [
              Text(
                words('empty_title'),
                textAlign: TextAlign.center,
                style: const TextStyle(fontFamily: Sky.display, fontSize: 28, fontWeight: FontWeight.w600),
              ),
              const SizedBox(height: 10),
              Text(words('empty'), textAlign: TextAlign.center, style: const TextStyle(color: Sky.muted)),
              if (chat.state == ChatState.notFound) _notFound(),
            ],
          ),
        ),
      );

  /// Newest at the bottom, and it stays there while an answer grows, unless the user has scrolled up.
  Widget _list() {
    final last = chat.exchanges.length - 1;
    return ListView.separated(
      reverse: true,
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 16),
      itemCount: chat.exchanges.length,
      separatorBuilder: (_, _) => const SizedBox(height: 26),
      itemBuilder: (_, index) {
        final exchange = ExchangeView(
          exchange: chat.exchanges[last - index],
          words: words,
          onAskAgain: index == 0 && chat.canAsk ? chat.askAgain : null,
        );
        if (index > 0 || chat.state != ChatState.notFound) return exchange;
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [exchange, _notFound()]);
      },
    );
  }
}
