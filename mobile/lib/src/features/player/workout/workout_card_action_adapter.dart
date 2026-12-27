abstract interface class WorkoutCardActionAdapter {
  Future<bool> share();
  Future<bool> save();
  void dispose();
}

/// An adapter that can put the card in the phone's gallery without another app.
abstract interface class WorkoutCardGallerySaver {
  /// Whether the last save reached the gallery, so the screen can say so.
  bool get savedToGallery;
}
