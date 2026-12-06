/// <reference types="vite/client" />

declare const __EMS_BUILD_TAG__: string
declare const __EMS_BUILD_AT__: string

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<{}, {}, any>
  export default component
}
