import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:sign_in_with_apple/sign_in_with_apple.dart';

/// What one Sign in with Apple sheet produced (#919).
sealed class AppleAuthOutcome {
  const AppleAuthOutcome();
}

/// Apple confirmed the person. [rawNonce] is the value whose SHA-256 Apple put
/// in [identityToken]; the server checks it. [givenName] is shared only on the
/// first authorization.
final class AppleAuthSuccess extends AppleAuthOutcome {
  const AppleAuthSuccess({
    required this.identityToken,
    required this.authorizationCode,
    required this.rawNonce,
    this.givenName,
  });

  final String identityToken;
  final String authorizationCode;
  final String rawNonce;
  final String? givenName;
}

final class AppleAuthCanceled extends AppleAuthOutcome {
  const AppleAuthCanceled();
}

final class AppleAuthFailed extends AppleAuthOutcome {
  const AppleAuthFailed(this.message);
  final String message;
}

/// Sign in with Apple behind a seam, so tests use a fake.
abstract class AppleAuthGateway {
  /// Shown only on iOS, where App Review requires it beside Google (#919).
  bool get isAvailable;

  Future<AppleAuthOutcome> authenticate();
}

class NativeAppleAuthGateway implements AppleAuthGateway {
  const NativeAppleAuthGateway();

  @override
  bool get isAvailable => !kIsWeb && defaultTargetPlatform == TargetPlatform.iOS;

  @override
  Future<AppleAuthOutcome> authenticate() async {
    final String rawNonce = generateNonce();
    try {
      final AuthorizationCredentialAppleID credential =
          await SignInWithApple.getAppleIDCredential(
        scopes: <AppleIDAuthorizationScopes>[
          AppleIDAuthorizationScopes.email,
          AppleIDAuthorizationScopes.fullName,
        ],
        nonce: sha256OfNonce(rawNonce),
      );
      final String? token = credential.identityToken;
      if (token == null || token.isEmpty) {
        return const AppleAuthFailed('Apple did not return a sign-in token.');
      }
      return AppleAuthSuccess(
        identityToken: token,
        authorizationCode: credential.authorizationCode,
        rawNonce: rawNonce,
        givenName: credential.givenName,
      );
    } on SignInWithAppleAuthorizationException catch (error) {
      if (error.code == AuthorizationErrorCode.canceled) {
        return const AppleAuthCanceled();
      }
      return AppleAuthFailed(error.message);
    } on Object {
      return const AppleAuthFailed('Sign in with Apple is unavailable right now.');
    }
  }
}

/// A random, URL-safe nonce of 32 bytes.
String generateNonce([Random? random]) {
  final Random source = random ?? Random.secure();
  return base64Url
      .encode(List<int>.generate(32, (_) => source.nextInt(256)))
      .replaceAll('=', '');
}

/// The hex SHA-256 Apple embeds in the token for [rawNonce].
String sha256OfNonce(String rawNonce) =>
    sha256.convert(utf8.encode(rawNonce)).toString();
