import { loadEnv } from 'vite';
import { defineConfig } from 'wxt';

const LOCAL_HOSTS = ['http://localhost:8000/*', 'http://127.0.0.1:8000/*'];

export default defineConfig({
  manifest: ({ mode }) => {
    // 운영 빌드는 .env.production(또는 환경 변수)의 WXT_API_BASE 서버 권한만 갖는다. 없으면 로컬 서버.
    const apiBase = process.env.WXT_API_BASE || loadEnv(mode, process.cwd(), 'WXT_').WXT_API_BASE;
    return {
      name: '리얼로그',
      description:
        '네이버 검색 결과의 블로그·카페 글에 광고·양산형 의심도 배지를 붙여, 직접 경험을 담은 진짜 후기를 골라 보도록 돕습니다.',
      permissions: ['storage'],
      host_permissions: apiBase ? [`${new URL(apiBase).origin}/*`] : LOCAL_HOSTS,
      // 옵션에서 다른 API 서버 주소를 지정하면 그때 해당 주소 권한만 요청한다.
      optional_host_permissions: ['https://*/*', 'http://*/*'],
    };
  },
});
