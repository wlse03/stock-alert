#!/usr/bin/env bash
# 리포트 사이트(gh-pages 브랜치)를 site/ 폴더로 가져오거나(pull) 올린다(push).
set -euo pipefail
REMOTE="https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"

if [ "$1" = "pull" ]; then
  if git ls-remote --exit-code --heads "$REMOTE" gh-pages >/dev/null 2>&1; then
    git clone --quiet --depth 1 --branch gh-pages "$REMOTE" site
  else
    mkdir -p site && cd site && git init --quiet -b gh-pages && git remote add origin "$REMOTE"
  fi
  exit 0
fi

# push
[ -d site ] || exit 0
cd site
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add -A
if git diff --cached --quiet; then echo "사이트 변경 없음"; exit 0; fi
git commit --quiet -m "report $(TZ=Asia/Seoul date '+%Y-%m-%d %H:%M')"
for i in 1 2 3; do  # 리포트와 감시가 동시에 올리면 합쳐서 다시 시도
  if git push --quiet origin gh-pages; then break; fi
  [ "$i" = 3 ] && exit 1
  git pull --quiet --rebase -X theirs origin gh-pages
done
echo "리포트 사이트 업데이트 완료"
