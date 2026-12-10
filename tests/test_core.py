import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from discord.gateway import DiscordVoiceWebSocket

os.environ.setdefault("GEMINI_API_KEY", "test-key-not-used")
os.environ.setdefault("GROQ_API_KEY", "test-key-not-used")

from database import database
from services.admin_access import boleh_menggunakan_kick
from services.diagnostics import format_status_report
from services.identity import BOS_ALGI_IDS, is_bos_algi
from database.database import get_quota_status
from services.gemini_client import _bangun_context
from services.penjadwal import parse_jadwal
from services.router import _putuskan_route, ask_ai
from services.groq_client import _bangun_messages
from services.waktu import WIB
from services.kuis import parse_questions
from services.voice_assistant import (
    DaveAwareVoiceWebSocket,
    SpeechSink,
    _pcm_rms,
    _wav_bytes,
)
from datetime import datetime


class QuizGenerationTests(unittest.TestCase):
    def test_accepts_questions_for_user_defined_material_without_fixed_topic_tags(self):
        data = {
            "questions": [
                {
                    "question": "Apa fungsi XOR?",
                    "options": {
                        "A": "Benar bila input berbeda",
                        "B": "Selalu benar",
                        "C": "Membalik satu input",
                    },
                    "answer": "A",
                    "explanation": "XOR benar bila tepat satu input benar.",
                },
            ],
        }

        questions = parse_questions(json.dumps(data), 1)

        self.assertEqual(questions[0]["question"], "Apa fungsi XOR?")
        self.assertNotIn("topic_ids", questions[0])

    def test_accepts_any_requested_subject_without_a_builtin_syllabus(self):
        data = {
            "questions": [
                {
                    "question": "Apa penyebab hujan?",
                    "options": {
                        "A": "Kondensasi uap air",
                        "B": "Rotasi bumi",
                        "C": "Gravitasi bulan",
                    },
                    "answer": "A",
                    "explanation": "Hujan terbentuk setelah uap air mengembun.",
                },
            ],
        }

        questions = parse_questions(json.dumps(data), 1)

        self.assertEqual(questions[0]["answer"], "A")


class QuizPromptTests(unittest.IsolatedAsyncioTestCase):
    async def test_quiz_prompt_uses_structured_json_and_user_material(self):
        from services import kuis

        data = {"questions": []}
        for index in range(21):
            data["questions"].append({
                "question": f"Soal astronomi {index}",
                "options": {"A": "A", "B": "B", "C": "C"},
                "answer": "A",
                "explanation": "A benar.",
            })

        with (
            patch.object(
                kuis.gemini_client.models,
                "generate_content",
                side_effect=[
                    SimpleNamespace(
                        text=json.dumps({"questions": data["questions"][:10]})
                    ),
                    SimpleNamespace(
                        text=json.dumps({"questions": data["questions"][10:20]})
                    ),
                    SimpleNamespace(
                        text=json.dumps({"questions": data["questions"][20:]})
                    ),
                ],
            ) as generate_content,
        ):
            questions = await kuis._buat_soal(
                "astronomi: fase bulan dan gerhana",
                21,
                123,
            )

        self.assertEqual(len(questions), 21)
        self.assertEqual(generate_content.call_count, 3)
        prompts = [
            call.kwargs["contents"]
            for call in generate_content.call_args_list
        ]
        self.assertTrue(all(
            "astronomi: fase bulan dan gerhana" in prompt
            for prompt in prompts
        ))
        self.assertTrue(all(
            call.kwargs["config"].response_mime_type == "application/json"
            and call.kwargs["config"].response_schema == kuis._SKEMA_SOAL
            for call in generate_content.call_args_list
        ))

    async def test_logic_quiz_prompt_requires_deductive_story_questions(self):
        from services import kuis

        data = {
            "questions": [{
                "question": (
                    "Di sebuah perpustakaan, hanya satu dari tiga petunjuk "
                    "yang benar. Petunjuk A menyebut buku ada di rak merah, "
                    "B menyebut buku tidak ada di rak biru, dan C menyebut "
                    "buku ada di rak biru. Buku hanya berada di satu rak. "
                    "Di rak mana buku itu berada?"
                ),
                "options": {
                    "A": "Rak merah",
                    "B": "Rak biru",
                    "C": "Tidak dapat ditentukan",
                },
                "answer": "A",
                "explanation": (
                    "Uji tiap kemungkinan terhadap syarat satu petunjuk benar. "
                    "Hanya rak merah yang memenuhi syarat tersebut."
                ),
            }],
        }

        with patch.object(
            kuis.gemini_client.models,
            "generate_content",
            return_value=SimpleNamespace(text=json.dumps(data)),
        ) as generate_content:
            questions = await kuis._buat_soal(
                "deduksi dan pemecahan masalah",
                1,
                123,
                mode=kuis.MODE_KUIS_LOGIKA,
            )

        self.assertEqual(len(questions), 1)
        prompt = generate_content.call_args.kwargs["contents"]
        for requirement in (
            "soal cerita",
            "penalaran logis terstruktur",
            "asumsi tersembunyi",
            "tepat satu jawaban",
            "langkah deduksi secara berurutan",
        ):
            self.assertIn(requirement, prompt)
        self.assertEqual(
            generate_content.call_args.kwargs["config"].response_schema,
            kuis._SKEMA_SOAL,
        )

    async def test_logic_quiz_prompt_avoids_previously_generated_stories(self):
        from services import kuis

        first_questions = [{
            "question": f"Cerita deduksi {index} tentang penjaga museum.",
            "options": {"A": "A", "B": "B", "C": "C"},
            "answer": "A",
            "explanation": "Langkah deduksi menunjukkan A benar.",
        } for index in range(10)]
        second_question = {
            "question": "Cerita deduksi kedua tentang jadwal kereta.",
            "options": {"A": "A", "B": "B", "C": "C"},
            "answer": "B",
            "explanation": "Langkah deduksi menunjukkan B benar.",
        }

        with patch.object(
            kuis.gemini_client.models,
            "generate_content",
            side_effect=[
                SimpleNamespace(
                    text=json.dumps({"questions": first_questions})
                ),
                SimpleNamespace(text=json.dumps({"questions": [second_question]})),
            ],
        ) as generate_content:
            questions = await kuis._buat_soal(
                "deduksi",
                11,
                123,
                mode=kuis.MODE_KUIS_LOGIKA,
            )

        self.assertEqual(len(questions), 11)
        second_prompt = generate_content.call_args_list[1].kwargs["contents"]
        self.assertIn(first_questions[-1]["question"], second_prompt)

    async def test_empty_gemini_response_has_a_clear_generation_error(self):
        from services import kuis

        with (
            patch.object(
                kuis.gemini_client.models,
                "generate_content",
                return_value=SimpleNamespace(text=None),
            ),
            patch.object(
                kuis,
                "ask_groq",
                return_value="not valid JSON",
            ) as ask_groq,
        ):
            with self.assertRaisesRegex(
                kuis.KuisGenerationError,
                "Gemini dan Groq gagal",
            ):
                await kuis._buat_soal("astronomi", 1, 123)
        ask_groq.assert_called_once()

    async def test_temporary_gemini_unavailable_error_is_retried(self):
        from google.genai.errors import APIError
        from services import kuis

        data = {
            "questions": [{
                "question": "Apa itu astronomi?",
                "options": {"A": "Ilmu benda langit", "B": "Ilmu tanah", "C": "Ilmu bahasa"},
                "answer": "A",
                "explanation": "Astronomi mempelajari benda langit.",
            }],
        }
        response = SimpleNamespace(text=json.dumps(data))

        with (
            patch.object(
                kuis.gemini_client.models,
                "generate_content",
                side_effect=[
                    APIError(
                        503,
                        {"error": {
                            "status": "UNAVAILABLE",
                            "message": "Model is experiencing high demand.",
                        }},
                    ),
                    response,
                ],
            ) as generate_content,
            patch.object(kuis.asyncio, "sleep", new=AsyncMock()) as sleep,
        ):
            questions = await kuis._buat_soal("astronomi", 1, 123)

        self.assertEqual(len(questions), 1)
        self.assertEqual(generate_content.call_count, 2)
        sleep.assert_awaited_once_with(kuis.JEDA_ULANG_GEMINI_DETIK)

    async def test_gemini_unavailable_falls_back_to_groq_after_retries(self):
        from google.genai.errors import APIError
        from services import kuis

        error = APIError(
            503,
            {"error": {
                "status": "UNAVAILABLE",
                "message": "Model is experiencing high demand.",
            }},
        )
        groq_response = json.dumps({
            "questions": [{
                "question": "Apa itu astronomi?",
                "options": {
                    "A": "Ilmu benda langit",
                    "B": "Ilmu tanah",
                    "C": "Ilmu bahasa",
                },
                "answer": "A",
                "explanation": "Astronomi mempelajari benda langit.",
            }],
        })

        with (
            patch.object(
                kuis.gemini_client.models,
                "generate_content",
                side_effect=error,
            ) as generate_content,
            patch.object(kuis.asyncio, "sleep", new=AsyncMock()),
            patch.object(
                kuis,
                "ask_groq",
                return_value=groq_response,
            ) as ask_groq,
        ):
            questions = await kuis._buat_soal("astronomi", 1, 123)

        self.assertEqual(
            generate_content.call_count,
            kuis.MAKS_PERCOBAAN_GEMINI,
        )
        self.assertEqual(len(questions), 1)
        ask_groq.assert_called_once()
        self.assertIn(
            "skema JSON",
            ask_groq.call_args.kwargs["system_instructions"],
        )

    async def test_invalid_gemini_json_falls_back_to_groq(self):
        from services import kuis

        response_json = json.dumps({
            "questions": [{
                "question": "Berapa hasil dua tambah dua?",
                "options": {"A": "4", "B": "5", "C": "6"},
                "answer": "A",
                "explanation": "Dua ditambah dua sama dengan empat.",
            }],
        })
        with (
            patch.object(
                kuis.gemini_client.models,
                "generate_content",
                return_value=SimpleNamespace(text="not JSON"),
            ),
            patch.object(
                kuis,
                "ask_groq",
                return_value=response_json,
            ) as ask_groq,
        ):
            questions = await kuis._buat_soal("matematika dasar", 1, 123)

        self.assertEqual(questions[0]["answer"], "A")
        ask_groq.assert_called_once()


class QuizResultPresentationTests(unittest.IsolatedAsyncioTestCase):
    async def test_final_answer_review_is_sent_as_embed(self):
        import discord
        from services import kuis

        questions = [{
            "question": "Apa jawaban yang benar?",
            "options": {"A": "Pilihan benar", "B": "Pilihan salah", "C": "Pilihan lain"},
            "answer": "A",
            "explanation": "Pilihan A adalah jawaban yang benar.",
        }]
        session = kuis.SesiKuis(questions, "materi uji", 123)
        view = kuis._SoalView(session)
        interaction = SimpleNamespace(
            response=SimpleNamespace(defer=AsyncMock()),
            edit_original_response=AsyncMock(),
            followup=SimpleNamespace(send=AsyncMock()),
            message=object(),
        )

        await view.children[0].callback(interaction)

        interaction.response.defer.assert_awaited_once_with()
        interaction.edit_original_response.assert_awaited_once()
        interaction.followup.send.assert_awaited_once()
        kwargs = interaction.followup.send.await_args.kwargs
        self.assertIsInstance(kwargs["embed"], discord.Embed)
        self.assertEqual(kwargs["embed"].title, "Rekap seluruh hasil kuis")
        self.assertIn("BENAR", kwargs["embed"].description)
        self.assertIn("Jawaban benar", kwargs["embed"].description)
        self.assertEqual(kwargs["embed"].footer.text, "Materi: materi uji")

    async def test_next_question_acknowledges_component_before_editing(self):
        from services import kuis

        questions = [{
            "question": f"Soal {index}",
            "options": {"A": "A", "B": "B", "C": "C"},
            "answer": "A",
            "explanation": "A benar.",
        } for index in range(2)]
        session = kuis.SesiKuis(questions, "materi uji", 123)
        view = kuis._LanjutView(session)
        interaction = SimpleNamespace(
            response=SimpleNamespace(defer=AsyncMock()),
            edit_original_response=AsyncMock(),
            message=object(),
        )

        await view.children[0].callback(interaction)

        interaction.response.defer.assert_awaited_once_with()
        interaction.edit_original_response.assert_awaited_once()
        self.assertEqual(session.index, 1)
        self.assertIsInstance(
            interaction.edit_original_response.await_args.kwargs["view"],
            kuis._SoalView,
        )


class QuizQuestionCountTests(unittest.IsolatedAsyncioTestCase):
    async def test_user_can_choose_one_or_one_hundred_questions(self):
        from services import kuis

        for count in (1, 100):
            with self.subTest(count=count):
                status = SimpleNamespace()
                interaction = SimpleNamespace(
                    guild=object(),
                    user=SimpleNamespace(id=123),
                    response=SimpleNamespace(defer=AsyncMock()),
                    edit_original_response=AsyncMock(return_value=status),
                )
                questions = [
                    {
                        "question": f"Question {index}",
                        "options": {"A": "A", "B": "B", "C": "C"},
                        "answer": "A",
                        "explanation": "A is correct.",
                    }
                    for index in range(count)
                ]

                with (
                    patch.object(
                        kuis,
                        "get_user_by_discord_id",
                        return_value={"verified": 1},
                    ),
                    patch.object(
                        kuis,
                        "_buat_soal",
                        new=AsyncMock(return_value=questions),
                    ) as make_questions,
                ):
                    await kuis.proses_interaksi_kuis(
                        interaction,
                        "user-defined subject",
                        count,
                    )

                interaction.response.defer.assert_awaited_once_with(
                    thinking=True
                )
                self.assertEqual(make_questions.await_args.args[1], count)
                self.assertEqual(
                    interaction.edit_original_response.await_count,
                    2,
                )

    async def test_rejects_more_than_one_hundred_questions(self):
        from services import kuis

        interaction = SimpleNamespace(
            guild=object(),
            user=SimpleNamespace(id=123),
            response=SimpleNamespace(send_message=AsyncMock()),
            edit_original_response=AsyncMock(),
        )

        with (
            patch.object(
                kuis,
                "get_user_by_discord_id",
                return_value={"verified": 1},
            ),
            patch.object(kuis, "_buat_soal", new=AsyncMock()) as make_questions,
        ):
            await kuis.proses_interaksi_kuis(
                interaction,
                "user-defined subject",
                101,
            )

        interaction.response.send_message.assert_awaited_once()
        make_questions.assert_not_awaited()
        self.assertIn(
            "100",
            interaction.response.send_message.await_args.args[0],
        )


class IdentityTests(unittest.TestCase):
    def test_only_configured_discord_ids_are_bos(self):
        bos_id = next(iter(BOS_ALGI_IDS))
        non_bos_id = bos_id + 1

        self.assertTrue(is_bos_algi(bos_id))
        self.assertFalse(is_bos_algi(non_bos_id))
        self.assertFalse(is_bos_algi(None))


class AdminAccessTests(unittest.TestCase):
    def test_kick_requires_bos_identity_and_server_permission(self):
        permissions = SimpleNamespace(kick_members=True)

        self.assertTrue(boleh_menggunakan_kick(True, permissions))
        self.assertFalse(
            boleh_menggunakan_kick(
                False,
                permissions,
            )
        )
        self.assertFalse(
            boleh_menggunakan_kick(
                True,
                SimpleNamespace(kick_members=False),
            )
        )
        self.assertFalse(boleh_menggunakan_kick(True, SimpleNamespace()))


class DatabaseQuotaTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = Path(self.temp_dir.name) / "test.db"
        database.initialize_database()

    def tearDown(self):
        database.DATABASE_PATH = self.original_database_path
        self.temp_dir.cleanup()

    def test_regular_user_quota_is_persistent_and_bos_is_unlimited(self):
        user_id = "123456789012345678"
        bos_id = str(next(iter(BOS_ALGI_IDS)))
        database.create_user("test user", user_id)
        database.create_user("test bos", bos_id)

        date = "2026-11-04"
        for _ in range(10):
            database.increment_daily_chat_count(user_id, date)

        quota = get_quota_status(user_id, date)
        self.assertEqual(quota["terpakai"], 10)
        self.assertFalse(quota["boleh"])
        self.assertTrue(get_quota_status(bos_id, date)["unlimited"])

    def test_foreign_keys_are_enforced_for_memory_and_conversation_writes(self):
        connection = database.get_connection()
        try:
            self.assertEqual(
                connection.execute("PRAGMA foreign_keys").fetchone()[0],
                1,
            )
        finally:
            connection.close()

        with self.assertRaises(database.sqlite3.IntegrityError):
            database.save_conversation(999999, "user", "orphan")

        with self.assertRaises(database.sqlite3.IntegrityError):
            database.save_memory(999999, "orphan")


class DiagnosticsTests(unittest.TestCase):
    def test_report_distinguishes_configuration_from_live_api_health(self):
        report = format_status_report(
            discord_ready=True,
            database_ready=False,
            scheduler_running=True,
            gemini_configured=True,
            gemini_ready=False,
            groq_configured=False,
            groq_ready=False,
        )

        self.assertIn("SQLite: gagal (lihat log bot)", report)
        self.assertIn("Gemini API: gagal (lihat log bot)", report)
        self.assertIn("Groq API: API key belum dikonfigurasi", report)


class RoutingTests(unittest.TestCase):
    def test_known_questions_use_expected_ai_routes(self):
        self.assertEqual(_putuskan_route("2+2")[0], "GROQ")
        self.assertEqual(
            _putuskan_route("berapa harga emas hari ini")[0],
            "GEMINI_SEARCH",
        )
        self.assertEqual(
            _putuskan_route("kenapa error NoneType di Python")[0],
            "GEMINI",
        )


class VoiceAudioTests(unittest.TestCase):
    def test_pcm_is_wrapped_as_mono_stereo_compatible_wav(self):
        import io
        import wave

        pcm = b"\x01\x00" * 960
        with wave.open(io.BytesIO(_wav_bytes(pcm)), "rb") as wav_file:
            self.assertEqual(wav_file.getnchannels(), 2)
            self.assertEqual(wav_file.getsampwidth(), 2)
            self.assertEqual(wav_file.getframerate(), 48_000)
            self.assertEqual(wav_file.readframes(960), pcm)

    def test_pcm_rms_distinguishes_silence_from_speech(self):
        self.assertEqual(_pcm_rms(b"\x00\x00" * 960), 0)
        self.assertGreater(_pcm_rms(b"\xe8\x03" * 960), 350)


class VoiceCaptureTests(unittest.IsolatedAsyncioTestCase):
    async def test_sink_queues_one_speech_segment_after_silence(self):
        from types import SimpleNamespace

        queue = asyncio.Queue(maxsize=10)
        sink = SpeechSink(asyncio.get_running_loop(), queue)
        member = SimpleNamespace(id=1, bot=False)
        voiced_frame = b"\xe8\x03" * 1920
        silent_frame = b"\x00\x00" * 1920
        times = [index * 0.02 for index in range(20)]
        times.extend(0.4 + index * 0.02 for index in range(41))

        with patch("services.voice_assistant.time.monotonic", side_effect=times):
            for _ in range(20):
                sink.write(member, SimpleNamespace(pcm=voiced_frame))
            for _ in range(41):
                sink.write(member, SimpleNamespace(pcm=silent_frame))

        await asyncio.sleep(0)
        queued_member, pcm = queue.get_nowait()
        self.assertIs(queued_member, member)
        self.assertEqual(len(pcm), len(voiced_frame) * 20)
        queue.task_done()


class DaveTransitionTests(unittest.IsolatedAsyncioTestCase):
    async def test_mls_welcome_prepares_transition_before_acknowledging(self):
        state = SimpleNamespace(
            dave_protocol_version=1,
            dave_pending_transitions={},
            dave_session=SimpleNamespace(
                ready=False,
                process_welcome=Mock(),
                prepare_transition=Mock(),
            ),
        )
        websocket = object.__new__(DaveAwareVoiceWebSocket)
        websocket._connection = state
        websocket.send_transition_ready = AsyncMock()
        message = b"\x00\x00\x1e\x00\x07welcome-data"

        await websocket.received_binary_message(message)

        state.dave_session.process_welcome.assert_called_once_with(b"welcome-data")
        state.dave_session.prepare_transition.assert_called_once_with(7, 1)
        self.assertEqual(state.dave_pending_transitions, {7: 1})
        websocket.send_transition_ready.assert_awaited_once_with(7)

    async def test_execute_transition_activates_dave_session(self):
        state = SimpleNamespace(
            dave_session=SimpleNamespace(
                execute_transition=Mock(return_value=True),
                ready=True,
            ),
        )
        websocket = object.__new__(DaveAwareVoiceWebSocket)
        websocket._connection = state
        message = {"op": 22, "d": {"transition_id": 9}}

        with patch.object(
            DiscordVoiceWebSocket,
            "received_message",
            new=AsyncMock(),
        ):
            await websocket.received_message(message)

        state.dave_session.execute_transition.assert_called_once_with(9)


class RoutingBehaviorTests(unittest.TestCase):
    def test_explicit_groq_route_skips_classifier(self):
        with patch("services.router.ask_groq", return_value="Hai, Bos.") as groq:
            answer = ask_ai("Lanjut ngobrol", route_override="GROQ")

        self.assertEqual(answer, "Hai, Bos.")
        groq.assert_called_once()

    def test_invalid_route_override_is_rejected(self):
        with self.assertRaises(ValueError):
            ask_ai("Lanjut ngobrol", route_override="UNKNOWN")

    def test_explicit_groq_route_falls_back_to_gemini_and_keeps_instructions(self):
        instructions = "Balas sebagai percakapan santai."
        with (
            patch(
                "services.router.ask_groq",
                side_effect=RuntimeError("provider unavailable"),
            ),
            patch(
                "services.router.ask_gemini",
                return_value="Respons cadangan.",
            ) as gemini,
        ):
            answer = ask_ai(
                "Lanjut ngobrol",
                route_override="GROQ",
                system_instructions=instructions,
            )

        self.assertEqual(answer, "Respons cadangan.")
        gemini.assert_called_once()
        self.assertEqual(
            gemini.call_args.kwargs["system_instructions"],
            instructions,
        )

    def test_interaction_instructions_are_added_to_groq_system_message(self):
        messages = _bangun_messages(
            "Hai",
            system_instructions="Gunakan percakapan yang kontekstual.",
        )

        self.assertIn(
            "Gunakan percakapan yang kontekstual.",
            messages[0]["content"],
        )

    def test_interaction_instructions_are_added_to_gemini_context(self):
        context = _bangun_context(
            "Hai",
            system_instructions="Jaga alur obrolan.",
        )

        self.assertIn("Jaga alur obrolan.", context)


class SchedulerParserTests(unittest.TestCase):
    def test_relative_schedule_parses_message_and_time(self):
        now = datetime(2026, 11, 4, 10, 0, tzinfo=WIB)

        result = parse_jadwal('10 menit lagi "halo"', sekarang=now)

        self.assertEqual(result["pesan"], "halo")
        self.assertEqual(result["waktu"], datetime(2026, 11, 4, 10, 10, tzinfo=WIB))
        self.assertIsNone(result["target_id"])


if __name__ == "__main__":
    unittest.main()
