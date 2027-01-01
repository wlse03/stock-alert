#!/usr/bin/env bash
# 카카오가 새 리프레시 토큰을 줬으면 GitHub Secret(KAKAO_REFRESH_TOKEN)을 자동으로 바꾼다.
set -uo pipefail
[ -s .new_refresh_token ] || exit 0
if [ -z "${GH_PAT:-}" ]; then
  echo "::warning::카카오 리프레시 토큰이 갱신됐지만 GH_PAT가 없어 저장하지 못했습니다. README '토큰 다시 발급'을 참고하세요."
  rm -f .new_refresh_token
  exit 0
fi
for i in 1 2 3; do
  if GH_TOKEN="$GH_PAT" gh secret set KAKAO_REFRESH_TOKEN --repo "$GITHUB_REPOSITORY" < .new_refresh_token; then
    echo "KAKAO_REFRESH_TOKEN 갱신 완료"
    rm -f .new_refresh_token
    exit 0
  fi
  sleep "$((i * 3))"
done
rm -f .new_refresh_token
echo "::error::새 카카오 토큰을 저장하지 못했습니다. GH_PAT가 만료됐거나 권한이 없는지 확인하세요."
exit 1
