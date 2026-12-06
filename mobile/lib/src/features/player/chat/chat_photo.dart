// Chat photo attachment preprocessing (#901).
//
// A photo picked for an assistant-chat message is decoded, downscaled so its
// longest side fits the upload limit, and re-encoded as JPEG — which drops
// any EXIF/location metadata the original carried, because re-encoding never
// writes the parsed tags back.

import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image/image.dart' as img;

import '../../../core/chat_models.dart';

/// The longest side of a photo sent to the assistant; larger photos are
/// downscaled to it, never upscaled.
const int chatPhotoMaxSide = 1280;

const int _defaultQuality = 80;
const int _fallbackQuality = 60;

enum ChatPhotoPreparationStatus { ready, undecodable, tooLarge }

/// The outcome of preparing one photo: a ready-to-send [ChatPhoto], a file
/// that could not be decoded, or a photo that stays over the upload limit
/// even at the fallback quality.
class ChatPhotoPreparationResult {
  const ChatPhotoPreparationResult.ready(this.photo)
      : status = ChatPhotoPreparationStatus.ready;

  const ChatPhotoPreparationResult.undecodable()
      : status = ChatPhotoPreparationStatus.undecodable,
        photo = null;

  const ChatPhotoPreparationResult.tooLarge()
      : status = ChatPhotoPreparationStatus.tooLarge,
        photo = null;

  final ChatPhotoPreparationStatus status;
  final ChatPhoto? photo;
}

/// How one photo is prepared for upload. Injectable so tests can substitute a
/// direct synchronous call: [prepareChatPhoto]'s isolate result never arrives
/// under a widget test's fake time.
typedef ChatPhotoPreparer = Future<ChatPhotoPreparationResult> Function(
  Uint8List bytes, {
  required int maxPhotoBytes,
});

/// The photo preparer the chat screen uses; the default is [prepareChatPhoto].
final Provider<ChatPhotoPreparer> chatPhotoPreparerProvider =
    Provider<ChatPhotoPreparer>((Ref ref) => prepareChatPhoto);

/// Prepares [bytes] for upload. Runs in a `compute()` isolate on mobile; on
/// the web, where isolates are unavailable, it runs directly.
Future<ChatPhotoPreparationResult> prepareChatPhoto(
  Uint8List bytes, {
  required int maxPhotoBytes,
}) {
  if (kIsWeb) {
    return Future<ChatPhotoPreparationResult>.value(
      prepareChatPhotoNow(bytes, maxPhotoBytes: maxPhotoBytes),
    );
  }
  return compute(
    (Uint8List input) =>
        prepareChatPhotoNow(input, maxPhotoBytes: maxPhotoBytes),
    bytes,
  );
}

/// The synchronous worker behind [prepareChatPhoto]: decodes [bytes],
/// downscales the longest side to at most [chatPhotoMaxSide] (never
/// upscaling), and re-encodes as JPEG — which drops any EXIF/location
/// metadata the original carried, because re-encoding never writes the parsed
/// tags back. A file that cannot be decoded is refused; a photo that stays
/// over [maxPhotoBytes] at quality 80 is re-encoded at quality 60, and one
/// that is still too big is refused.
ChatPhotoPreparationResult prepareChatPhotoNow(
  Uint8List bytes, {
  required int maxPhotoBytes,
}) {
  img.Image? decoded;
  try {
    decoded = img.decodeImage(bytes);
  } on Object {
    // Some decoders throw on corrupt or truncated bytes instead of returning
    // null; either way the photo is refused, never a crash (#901).
    decoded = null;
  }
  if (decoded == null) {
    return const ChatPhotoPreparationResult.undecodable();
  }
  // Bake the EXIF orientation into the pixels first, so the photo stays
  // upright once the orientation tag is stripped below.
  if (decoded.exif.imageIfd.hasOrientation &&
      decoded.exif.imageIfd.orientation != 1) {
    decoded = img.bakeOrientation(decoded);
  }
  final int longestSide = math.max(decoded.width, decoded.height);
  if (longestSide > chatPhotoMaxSide) {
    final double scale = chatPhotoMaxSide / longestSide;
    final int width = (decoded.width * scale).floor().clamp(
          1,
          chatPhotoMaxSide,
        );
    final int height = (decoded.height * scale).floor().clamp(
          1,
          chatPhotoMaxSide,
        );
    decoded = img.copyResize(
      decoded,
      width: width,
      height: height,
      interpolation: img.Interpolation.average,
    );
  }
  // Re-encoding must not carry EXIF or location metadata (#901): clear the
  // parsed EXIF — including the GPS IFD — and any ICC profile the decoder
  // preserved, so the encoder writes a clean JFIF.
  decoded
    ..exif = img.ExifData()
    ..iccProfile = null;
  final ChatPhoto? atDefaultQuality = _encode(
    decoded,
    _defaultQuality,
    maxPhotoBytes,
  );
  if (atDefaultQuality != null) {
    return ChatPhotoPreparationResult.ready(atDefaultQuality);
  }
  final ChatPhoto? atFallbackQuality = _encode(
    decoded,
    _fallbackQuality,
    maxPhotoBytes,
  );
  if (atFallbackQuality != null) {
    return ChatPhotoPreparationResult.ready(atFallbackQuality);
  }
  return const ChatPhotoPreparationResult.tooLarge();
}

ChatPhoto? _encode(img.Image image, int quality, int maxPhotoBytes) {
  final Uint8List jpeg = img.JpegEncoder(quality: quality).encode(image);
  if (jpeg.lengthInBytes > maxPhotoBytes) {
    return null;
  }
  return ChatPhoto(bytes: jpeg, mediaType: 'image/jpeg');
}
