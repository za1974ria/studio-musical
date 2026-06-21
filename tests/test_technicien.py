"""Etat REEL des dependances — rien n'est mocke "ok"."""

from studio import technicien


def test_report_structure_is_real():
    report = technicien.check_dependencies()
    # Chaque champ provient d'une verification effective, pas d'un defaut.
    assert set(report) >= {"fluidsynth", "soundfont", "python_libs", "all_ready"}
    assert isinstance(report["all_ready"], bool)


def test_fluidsynth_detected_and_executable():
    binary = technicien.find_fluidsynth()
    assert binary is not None, "fluidsynth introuvable (PATH ou vendor/)"
    version = technicien.fluidsynth_version(binary)
    assert version and "version" in version.lower()


def test_soundfont_detected():
    sf2 = technicien.find_soundfont()
    assert sf2 is not None, "aucune soundfont GM (FluidR3 ou TimGM6mb)"
    # Depuis la bascule, le GM par defaut peut etre un .sf3 (MuseScore_General)
    # teste en premier dans find_soundfont() ; .sf2 reste accepte en fallback.
    assert sf2.endswith((".sf2", ".sf3"))


def test_python_libs_all_present():
    report = technicien.check_dependencies()
    libs = report["python_libs"]
    for name in ("music21", "mido", "pretty_midi", "numpy", "soundfile"):
        assert libs[name]["present"], f"{name} absent: {libs[name]}"


def test_require_ready_passes_on_this_machine():
    # La machine etant equipee (technicien vendorise fluidsynth), require_ready
    # ne doit PAS lever. Le report renvoye reflete l'etat reel.
    report = technicien.require_ready()
    assert report["fluidsynth"]["present"]
    assert report["soundfont"]["present"]
