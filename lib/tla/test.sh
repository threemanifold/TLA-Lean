#!/bin/sh
# Unit tests for Eventarc.tla: EventarcTest.tla against EventarcTest.expect.
cd "$(dirname "$0")" && exec ./expect.sh EventarcTest.tla EventarcTest.expect
