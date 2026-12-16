import os

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError


def create_bucket():
    endpoint = (
        os.getenv("AWS_S3_ENDPOINT_URL")
        or os.getenv("MINIO_ENDPOINT")
        or "http://minio:9000"
    )
    access_key = os.getenv(
        "AWS_ACCESS_KEY_ID",
        os.getenv("MINIO_ROOT_USER", "minioadmin"),
    )
    secret_key = os.getenv(
        "AWS_SECRET_ACCESS_KEY",
        os.getenv("MINIO_ROOT_PASSWORD", "minioadmin"),
    )
    bucket_name = os.getenv("MINIO_BUCKET_NAME", "3dprint-models")
    region = os.getenv("AWS_S3_REGION_NAME", "us-east-1")

    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
        ),
    )

    try:
        client.head_bucket(Bucket=bucket_name)
    except EndpointConnectionError as error:
        message = "Could not connect to S3-compatible storage."
        raise RuntimeError(message) from error
    except ClientError as error:
        response = error.response
        code = response.get("Error", {}).get("Code")
        status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code not in {"404", "NoSuchBucket", "NotFound"} and status != 404:
            raise RuntimeError(
                f"Could not access storage bucket {bucket_name!r}."
            ) from error

        try:
            client.create_bucket(Bucket=bucket_name)
        except ClientError as create_error:
            create_code = create_error.response.get("Error", {}).get("Code")
            already_exists = {
                "BucketAlreadyExists",
                "BucketAlreadyOwnedByYou",
            }
            if create_code not in already_exists:
                raise RuntimeError(
                    f"Could not create storage bucket {bucket_name!r}."
                ) from create_error

        try:
            client.head_bucket(Bucket=bucket_name)
        except (ClientError, EndpointConnectionError) as verify_error:
            message = (
                f"Storage bucket {bucket_name!r} is not available "
                "after initialization."
            )
            raise RuntimeError(
                message
            ) from verify_error
        return True

    return False


if __name__ == "__main__":
    created = create_bucket()
    if created:
        print("Storage bucket is ready.")
    else:
        print("Storage bucket already exists.")
