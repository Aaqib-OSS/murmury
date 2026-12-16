from copilot import material


def test_vtt_voice_tags_merge_consecutive_speaker_turns(tmp_path):
    path = tmp_path / "zoom.vtt"
    path.write_text(
        "WEBVTT\n\n"
        "00:00:05.000 --> 00:00:08.500\n"
        "<v Alice>Welcome everyone.</v>\n\n"
        "00:00:09.000 --> 00:00:12.000\n"
        "<v Alice>Let's review the roadmap.</v>\n\n"
        "00:01:02.500 --> 00:01:05.000\n"
        "<v Bob>Sounds good.</v>\n",
        encoding="utf-8",
    )

    [source] = material.load([path])

    expected = (
        "[00:05] Alice: Welcome everyone. Let's review the roadmap.\n"
        "[01:02] Bob: Sounds good."
    )
    assert source.kind == "transcript"
    assert source.warning is None
    assert source.text == expected
    assert material.as_prompt([source]) == f'<source name="zoom.vtt" kind="transcript">\n{expected}\n</source>'


def test_vtt_prefix_speakers_and_merge(tmp_path):
    path = tmp_path / "meet.vtt"
    path.write_text(
        "WEBVTT\n\n"
        "00:00:10.000 --> 00:00:12.000\n"
        "Jane Doe: First point.\n\n"
        "00:00:13.000 --> 00:00:15.000\n"
        "Jane Doe: Second point.\n",
        encoding="utf-8",
    )

    [source] = material.load([path])

    assert source.text == "[00:10] Jane Doe: First point. Second point."


def test_srt_loads_and_merges_consecutive_speakers(tmp_path):
    path = tmp_path / "call.srt"
    path.write_text(
        "1\n"
        "00:00:01,200 --> 00:00:03,400\n"
        "Alice: Hello team.\n\n"
        "2\n"
        "00:00:04,000 --> 00:00:06,000\n"
        "Alice: Thanks for joining.\n\n"
        "3\n"
        "00:01:15,500 --> 00:01:18,000\n"
        "Bob: Happy to be here.\n",
        encoding="utf-8",
    )

    [source] = material.load([path])

    assert source.kind == "transcript"
    assert source.warning is None
    assert source.text == (
        "[00:01] Alice: Hello team. Thanks for joining.\n"
        "[01:15] Bob: Happy to be here."
    )


def test_transcript_over_one_hour_uses_hh_mm_ss(tmp_path):
    path = tmp_path / "long.vtt"
    path.write_text(
        "WEBVTT\n\n"
        "00:05:10.000 --> 00:05:12.000\n"
        "<v Alice>Early point.</v>\n\n"
        "01:02:03.500 --> 01:02:06.000\n"
        "<v Bob>Late point.</v>\n",
        encoding="utf-8",
    )

    [source] = material.load([path])

    assert source.text == (
        "[00:05:10] Alice: Early point.\n"
        "[01:02:03] Bob: Late point."
    )


def test_cues_without_speaker_are_kept_without_merging(tmp_path):
    path = tmp_path / "nospeaker.vtt"
    path.write_text(
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.000\n"
        "First line.\n\n"
        "00:00:04.000 --> 00:00:06.000\n"
        "Second line.\n",
        encoding="utf-8",
    )

    [source] = material.load([path])

    assert source.text == "[00:01] First line.\n[00:04] Second line."


def test_inline_tags_removed_and_entities_unescaped(tmp_path):
    path = tmp_path / "tags.vtt"
    path.write_text(
        "WEBVTT\n\n"
        "00:00:02.000 --> 00:00:05.000\n"
        "<v.loud Alice><b>Hello</b> &amp; <c.color>welcome</c> <00:00:03.000><i>everyone</i>.</v>\n",
        encoding="utf-8",
    )

    [source] = material.load([path])

    assert source.text == "[00:02] Alice: Hello & welcome everyone."


def test_bom_at_start_of_vtt_and_srt(tmp_path):
    vtt = tmp_path / "bom.vtt"
    vtt.write_bytes(
        "\ufeffWEBVTT\n\n00:00:01.000 --> 00:00:02.000\n<v Alice>Hi.</v>\n".encode("utf-8")
    )
    srt = tmp_path / "bom.srt"
    srt.write_bytes(
        "\ufeff1\n00:00:01,000 --> 00:00:02,000\nBob: Hi.\n".encode("utf-8")
    )

    vtt_src, srt_src = material.load([vtt, srt])

    assert vtt_src.text == "[00:01] Alice: Hi."
    assert srt_src.text == "[00:01] Bob: Hi."


def test_vtt_ignores_note_style_region_cue_ids_and_settings(tmp_path):
    path = tmp_path / "teams.vtt"
    path.write_text(
        "WEBVTT - Meeting recording\n\n"
        "NOTE This is a comment\nacross two lines\n\n"
        "STYLE\n::cue { color: white; }\n\n"
        "REGION\nid:r1\n\n"
        "cue-1\n"
        "00:01:02.500 --> 00:01:05.000 align:start position:0%\n"
        "<v Alice>Agenda item one.</v>\n",
        encoding="utf-8",
    )

    [source] = material.load([path])

    assert source.text == "[01:02] Alice: Agenda item one."


def test_malformed_timestamp_skips_only_that_cue(tmp_path):
    path = tmp_path / "bad_cue.vtt"
    path.write_text(
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:02.000\n"
        "<v Alice>First.</v>\n\n"
        "00:99:00.000 --> 00:99:05.000\n"
        "<v Bob>Bad minute.</v>\n\n"
        "not-a-time --> 00:00:10.000\n"
        "<v Bob>Bad format.</v>\n\n"
        "00:00:11.000 --> 00:00:14.000\n"
        "<v Bob>Valid.</v>\n",
        encoding="utf-8",
    )

    [source] = material.load([path])

    assert source.warning is None
    assert source.text == "[00:01] Alice: First.\n[00:11] Bob: Valid."


def test_empty_or_comment_only_transcript_warns(tmp_path):
    empty_srt = tmp_path / "empty.srt"
    empty_srt.write_text("", encoding="utf-8")
    notes_vtt = tmp_path / "notes.vtt"
    notes_vtt.write_text("WEBVTT\n\nNOTE nothing here\n", encoding="utf-8")

    s1, s2 = material.load([empty_srt, notes_vtt])

    assert s1.text == ""
    assert s1.warning == "no text found"
    assert s2.text == ""
    assert s2.warning == "no text found"


def test_vtt_multiple_voices_in_single_cue(tmp_path):
    path = tmp_path / "multi_voice.vtt"
    path.write_text(
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.000\n"
        "<v Alice>Can we ship Friday?</v> <v Bob>No, Monday.</v>\n",
        encoding="utf-8",
    )

    [source] = material.load([path])

    assert source.warning is None
    assert source.text == "[00:01] Alice: Can we ship Friday?\n[00:01] Bob: No, Monday."
