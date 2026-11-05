import base64
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from api import server
from llm import mathbong_client


class ImageGenerationTests(unittest.TestCase):
    def test_image_request_detection_requires_a_generation_request(self):
        self.assertTrue(server.is_image_request("앞에서 말한 분위기로 고양이 그림을 그려줘"))
        self.assertTrue(server.is_image_request("앞에서 이야기한 풍경을 그려줘"))
        self.assertTrue(server.is_image_request("Create an illustration of the previous scene"))
        self.assertFalse(server.is_image_request("이 이미지에 있는 내용을 설명해줘"))

    def test_chat_image_uses_history_to_build_prompt_then_saves_it(self):
        body = server.AskRequest(question="그 풍경을 그림으로 만들어줘", history=[
            server.HistoryMessage(role="user", content="비 오는 서울의 새벽 골목을 이야기하고 있었어.")])
        generated = {"path": "/tmp/image.png", "aspect_ratio": "1:1"}
        with patch.object(server.mathbong_client, "build_image_prompt", return_value="rainy Seoul alley" ) as build, \
                patch.object(server, "image_generate", return_value=generated) as generate:
            result = server.create_conversation_image(body)
        self.assertEqual(result, generated)
        build.assert_called_once_with(body.question, [message.model_dump() for message in body.history], None)
        self.assertEqual(generate.call_args.args[0].prompt, "rainy Seoul alley")
    def test_provider_image_request_uses_selected_aspect_ratio(self):
        response = {"data": [{"b64_json": base64.b64encode(b"image").decode(), "mime_type": "image/png"}]}
        handle = io.StringIO(json.dumps(response))
        handle.__enter__ = lambda: handle
        handle.__exit__ = lambda *args: None
        with patch.dict("os.environ", {"MATHBONG_API_KEY": "test"}), \
                patch.object(mathbong_client, "urlopen", return_value=handle) as send:
            image, mime_type = mathbong_client.generate_image("night city", "16:9")
        payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload["size"], "1536x864")
        self.assertEqual(payload["aspect_ratio"], "16:9")
        self.assertEqual(image, b"image")
        self.assertEqual(mime_type, "image/png")

    def test_api_persists_generated_image_locally(self):
        with TemporaryDirectory() as directory, \
                patch.object(server, "__file__", str(Path(directory) / "api/server.py")), \
                patch.object(server.mathbong_client, "generate_image", return_value=(b"image", "image/png")):
            result = server.image_generate(server.ImageGenerationRequest(prompt="a lantern", aspect_ratio="3:4"))
            saved_image = Path(result["path"]).read_bytes()
        self.assertEqual(result["aspect_ratio"], "3:4")
        self.assertTrue(result["path"].endswith(".png"))
        self.assertTrue(result["data_url"].startswith("data:image/png;base64,"))
        self.assertEqual(saved_image, b"image")


if __name__ == "__main__":
    unittest.main()
