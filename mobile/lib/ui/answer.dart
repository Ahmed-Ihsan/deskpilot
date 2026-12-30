import 'package:flutter/services.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:material_ui/material_ui.dart';

import '../chat/chat.dart';
import 'theme.dart';
import 'words.dart';

/// One question with its answer.
class ExchangeView extends StatelessWidget {
  const ExchangeView({super.key, required this.exchange, required this.words, this.onAskAgain});

  final Exchange exchange;
  final Words words;

  /// Null where it cannot be asked again.
  final VoidCallback? onAskAgain;

  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _question(),
          const SizedBox(height: 14),
          if (exchange.answer.isNotEmpty) AnswerText(exchange.answer),
          if (exchange.writing && exchange.answer.isEmpty)
            Semantics(
              liveRegion: true,
              child: Text(words('waiting'), style: const TextStyle(color: Sky.muted)),
            ),
          if (exchange.sources.isNotEmpty) _sources(),
          if (exchange.problem != null) _problem(),
          if (!exchange.writing && exchange.answer.isNotEmpty)
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: IconButton(
                tooltip: words('copy'),
                icon: const Icon(Icons.copy_rounded, size: 18, color: Sky.muted),
                onPressed: () {
                  Clipboard.setData(ClipboardData(text: exchange.answer));
                  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(words('copied'))));
                },
              ),
            ),
        ],
      );

  Widget _question() {
    final text = exchange.question.isEmpty ? words('spoken') : exchange.question;
    return Align(
      alignment: AlignmentDirectional.centerEnd,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 520),
        child: Container(
          margin: const EdgeInsetsDirectional.only(start: 40),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(
            color: Sky.accent.withValues(alpha: 0.18),
            borderRadius: BorderRadius.circular(16),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              if (exchange.photo != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(10),
                    child: Image.memory(
                      exchange.photo!,
                      height: 120,
                      cacheHeight: 360,
                      fit: BoxFit.cover,
                      semanticLabel: words('photo_on'),
                      errorBuilder: (_, _, _) => const Icon(Icons.broken_image_outlined),
                    ),
                  ),
                ),
              Text(
                text,
                textDirection: isRtl(text) ? TextDirection.rtl : TextDirection.ltr,
                style: exchange.question.isEmpty ? const TextStyle(color: Sky.muted) : null,
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _sources() => Padding(
        padding: const EdgeInsets.only(top: 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            for (final source in exchange.sources)
              Text(
                '${source.label}  \u2068${source.document}\u2069'
                '${source.page == null ? '' : ' · ${words('page')} ${source.page}'}',
                style: const TextStyle(color: Sky.muted, fontSize: 13),
              ),
          ],
        ),
      );

  Widget _problem() => Padding(
        padding: const EdgeInsets.only(top: 10),
        child: Wrap(
          spacing: 12,
          runSpacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Semantics(
              liveRegion: true,
              child: Text(
                words.problem(exchange.problem!, exchange.detail),
                style: TextStyle(color: exchange.problem == 'stopped' ? Sky.muted : Sky.red),
              ),
            ),
            if (onAskAgain != null)
              OutlinedButton.icon(
                onPressed: onAskAgain,
                icon: const Icon(Icons.refresh_rounded, size: 18),
                label: Text(words('ask_again')),
              ),
          ],
        ),
      );
}

/// What the model wrote. Nothing in it can open a page or fetch a picture.
class AnswerText extends StatelessWidget {
  const AnswerText(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) {
    final body = Theme.of(context).textTheme.bodyLarge!;
    TextStyle heading(double size) => body.copyWith(fontSize: size, fontWeight: FontWeight.w600);
    final code = body.copyWith(fontFamily: 'monospace', fontSize: 14, height: 1.45);
    return Directionality(
      textDirection: isRtl(text) ? TextDirection.rtl : TextDirection.ltr,
      child: MarkdownBody(
        data: text,
        imageBuilder: (_, _, alt) => Text(alt ?? '', style: body),
        styleSheet: MarkdownStyleSheet(
          p: body,
          a: body.copyWith(color: Sky.accent),
          strong: const TextStyle(fontWeight: FontWeight.w600),
          em: const TextStyle(fontStyle: FontStyle.italic),
          h1: heading(21),
          h2: heading(19),
          h3: heading(17),
          h4: heading(16),
          h5: heading(16),
          h6: heading(16),
          listBullet: body,
          listIndent: 22,
          blockSpacing: 10,
          code: code,
          codeblockPadding: const EdgeInsets.all(12),
          codeblockDecoration: BoxDecoration(color: Sky.panel, borderRadius: BorderRadius.circular(12)),
          blockquote: body.copyWith(color: Sky.muted),
          blockquotePadding: const EdgeInsetsDirectional.only(start: 12).resolve(Directionality.of(context)),
          blockquoteDecoration: const BoxDecoration(color: Sky.panel),
          tableHead: body.copyWith(fontWeight: FontWeight.w600, fontSize: 14),
          tableBody: body.copyWith(fontSize: 14),
          tableBorder: TableBorder.all(color: Sky.edge),
          tableCellsPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
          tableColumnWidth: const IntrinsicColumnWidth(),
          horizontalRuleDecoration: const BoxDecoration(border: Border(top: BorderSide(color: Sky.edge))),
        ),
      ),
    );
  }
}
