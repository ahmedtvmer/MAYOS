import 'package:flutter/services.dart';
import 'package:share_plus/share_plus.dart';

import 'workout_card_action_adapter.dart';

WorkoutCardActionAdapter createWorkoutCardActionAdapter(Uint8List pngBytes) =>
    NativeWorkoutCardActions(pngBytes);

class NativeWorkoutCardActions
    implements WorkoutCardActionAdapter, WorkoutCardGallerySaver {
  NativeWorkoutCardActions(this.pngBytes, {this.shareMenu = _shareThroughSystem});

  static const MethodChannel _gallery = MethodChannel('com.mayos/gallery');

  final Uint8List pngBytes;
  final Future<bool> Function(Uint8List) shareMenu;

  @override
  bool savedToGallery = false;

  @override
  Future<bool> share() => shareMenu(pngBytes);

  @override
  Future<bool> save() async {
    savedToGallery = await _saveToGallery();
    // Android 8 and 9 need a storage permission, so they keep the share menu.
    return savedToGallery || await shareMenu(pngBytes);
  }

  Future<bool> _saveToGallery() async {
    try {
      return await _gallery.invokeMethod<bool>('savePng', pngBytes) ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  @override
  void dispose() {}
}

Future<bool> _shareThroughSystem(Uint8List pngBytes) async {
  final ShareResult result = await SharePlus.instance.share(
    ShareParams(files: <XFile>[
      XFile.fromData(pngBytes, mimeType: 'image/png', name: 'mayos-workout.png'),
    ]),
  );
  return result.status != ShareResultStatus.dismissed;
}
