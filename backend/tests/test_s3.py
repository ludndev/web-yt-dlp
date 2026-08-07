from botocore.exceptions import ClientError

from app import s3_client


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "boom"}}, "HeadBucket")


def test_ensure_bucket_noop_when_bucket_exists(mocker):
    client = mocker.Mock()
    client.head_bucket.return_value = {}

    s3_client.ensure_bucket(client)

    client.head_bucket.assert_called_once_with(Bucket=s3_client.config.S3_BUCKET)
    client.create_bucket.assert_not_called()


def test_ensure_bucket_creates_when_missing(mocker):
    client = mocker.Mock()
    client.head_bucket.side_effect = _client_error("404")

    s3_client.ensure_bucket(client)

    client.create_bucket.assert_called_once_with(Bucket=s3_client.config.S3_BUCKET)


def test_ensure_bucket_ignores_already_owned_race(mocker):
    client = mocker.Mock()
    client.head_bucket.side_effect = _client_error("404")
    client.create_bucket.side_effect = _client_error("BucketAlreadyOwnedByYou")

    s3_client.ensure_bucket(client)  # should not raise


def test_ensure_bucket_reraises_unexpected_errors(mocker):
    client = mocker.Mock()
    client.head_bucket.side_effect = _client_error("404")
    client.create_bucket.side_effect = _client_error("AccessDenied")

    try:
        s3_client.ensure_bucket(client)
        assert False, "expected ClientError to propagate"
    except ClientError:
        pass


def test_upload_file_calls_boto3_upload(mocker):
    client = mocker.Mock()
    client.head_bucket.return_value = {}

    s3_client.upload_file("/tmp/video.mp4", "task-1/video.mp4", client=client)

    client.upload_file.assert_called_once_with(
        "/tmp/video.mp4", s3_client.config.S3_BUCKET, "task-1/video.mp4"
    )


def test_generate_presigned_url_uses_configured_expiry(mocker):
    client = mocker.Mock()
    client.generate_presigned_url.return_value = "https://signed.example/video.mp4"

    url = s3_client.generate_presigned_url("task-1/video.mp4", client=client)

    assert url == "https://signed.example/video.mp4"
    client.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={"Bucket": s3_client.config.S3_BUCKET, "Key": "task-1/video.mp4"},
        ExpiresIn=s3_client.config.S3_PRESIGNED_URL_EXPIRY,
    )


def test_build_object_key_strips_directories():
    assert s3_client.build_object_key("task-1", "../../etc/passwd") == "task-1/passwd"
    assert s3_client.build_object_key("task-1", "video.mp4") == "task-1/video.mp4"
