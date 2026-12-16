import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError

from scripts import init_s3


def client_error(code, status):
    return ClientError(
        {
            "Error": {"Code": code, "Message": "test"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "HeadBucket",
    )


class CreateBucketTests(unittest.TestCase):
    @patch.dict("os.environ", {}, clear=True)
    @patch("scripts.init_s3.boto3.client")
    def test_existing_bucket_is_left_unchanged(self, client_factory):
        client = client_factory.return_value

        created = init_s3.create_bucket()

        self.assertFalse(created)
        client.head_bucket.assert_called_once_with(Bucket="3dprint-models")
        client.create_bucket.assert_not_called()

    @patch.dict("os.environ", {}, clear=True)
    @patch("scripts.init_s3.boto3.client")
    def test_missing_bucket_is_created_and_verified(self, client_factory):
        client = client_factory.return_value
        client.head_bucket.side_effect = [
            client_error("404", 404),
            None,
        ]

        created = init_s3.create_bucket()

        self.assertTrue(created)
        client.create_bucket.assert_called_once_with(Bucket="3dprint-models")
        self.assertEqual(client.head_bucket.call_count, 2)

    @patch.dict("os.environ", {}, clear=True)
    @patch("scripts.init_s3.boto3.client")
    def test_access_denied_is_not_treated_as_missing_bucket(
        self, client_factory
    ):
        client = client_factory.return_value
        client.head_bucket.side_effect = client_error("403", 403)

        message = "Could not access storage bucket"
        with self.assertRaisesRegex(RuntimeError, message):
            init_s3.create_bucket()

        client.create_bucket.assert_not_called()

    @patch.dict(
        "os.environ",
        {
            "AWS_S3_ENDPOINT_URL": "http://storage:9000",
            "AWS_ACCESS_KEY_ID": "app-user",
            "AWS_SECRET_ACCESS_KEY": "app-secret",
            "MINIO_BUCKET_NAME": "models",
            "AWS_S3_REGION_NAME": "ru-1",
        },
        clear=True,
    )
    @patch("scripts.init_s3.boto3.client")
    def test_uses_configured_s3_credentials_and_endpoint(self, client_factory):
        init_s3.create_bucket()

        _, kwargs = client_factory.call_args
        self.assertEqual(kwargs["endpoint_url"], "http://storage:9000")
        self.assertEqual(kwargs["aws_access_key_id"], "app-user")
        self.assertEqual(kwargs["aws_secret_access_key"], "app-secret")
        self.assertEqual(kwargs["region_name"], "ru-1")
        client_factory.return_value.head_bucket.assert_called_once_with(
            Bucket="models"
        )


if __name__ == "__main__":
    unittest.main()
