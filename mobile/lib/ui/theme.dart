import 'package:material_ui/material_ui.dart';

/// The night sky of DeskPilot, from `ui/theme.py`.
abstract final class Sky {
  static const night = Color(0xFF121A3D);
  static const sky = Color(0xFF232A5A);
  static const dusk = Color(0xFF5A3F6E);
  static const sand = Color(0xFF241C3C);
  static const ink = Color(0xFF1C1530);
  static const text = Color(0xFFF4F2FB);
  static const muted = Color(0xFFC3C4DE);
  static const accent = Color(0xFFF7A8D8);
  static const green = Color(0xFF86DFAB);
  static const amber = Color(0xFFF6C263);
  static const red = Color(0xFFFF8B78);

  static const panel = Color(0x6B0D0E28);
  static const edge = Color(0x24FFFFFF);

  static const display = 'El Messiri';

  static const background = BoxDecoration(
    gradient: LinearGradient(
      begin: Alignment.topCenter,
      end: Alignment.bottomCenter,
      colors: [night, sky, dusk],
      stops: [0, 0.62, 1],
    ),
  );

  static ThemeData theme() {
    const scheme = ColorScheme.dark(
      primary: accent,
      onPrimary: ink,
      secondary: accent,
      onSecondary: ink,
      surface: sky,
      onSurface: text,
      error: red,
      onError: ink,
    );
    return ThemeData(
      colorScheme: scheme,
      fontFamily: 'IBM Plex Sans Arabic',
      scaffoldBackgroundColor: night,
      splashFactory: InkSparkle.splashFactory,
      snackBarTheme: SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
        backgroundColor: ink,
        contentTextStyle: const TextStyle(fontFamily: 'IBM Plex Sans Arabic', color: text, fontSize: 14),
        actionTextColor: accent,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      ),
      textTheme: const TextTheme(
        bodyLarge: TextStyle(fontSize: 16, height: 1.55),
        bodyMedium: TextStyle(fontSize: 15, height: 1.5),
      ).apply(bodyColor: text, displayColor: text),
    );
  }
}
