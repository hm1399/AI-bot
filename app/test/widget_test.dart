import 'package:flutter_test/flutter_test.dart';
import 'package:hooks_riverpod/hooks_riverpod.dart';
import 'package:ai_bot_app/main.dart';

void main() {
  testWidgets('app boots', (WidgetTester tester) async {
    await tester.pumpWidget(const ProviderScope(child: AiBotApp()));
    await tester.pumpAndSettle();

    expect(find.text('Step 1'), findsOneWidget);
    expect(find.text('Connect to Backend'), findsOneWidget);
    expect(find.text('Validate Connection'), findsOneWidget);
    expect(find.text('Use HTTPS / WSS'), findsOneWidget);
  });
}
