import { ref, type Ref, watch } from 'vue'
import { codeNameLabel, codeNameMatches, type CodeNameItem } from '@/utils/codeNameSearch'

/** 可过滤下拉：选项同步 source，按码/名/去前缀数字匹配。 */
export function useCodeNameSelect<T extends CodeNameItem>(source: Ref<T[]>) {
  const options = ref<T[]>([]) as Ref<T[]>

  function syncAll() {
    options.value = source.value.slice()
  }

  function filterMethod(query: string) {
    const q = (query || '').trim()
    options.value = q ? source.value.filter((c) => codeNameMatches(c, q)) : source.value.slice()
  }

  function onVisibleChange(open: boolean) {
    if (open) syncAll()
  }

  function setSource(list: T[]) {
    source.value = list
    syncAll()
  }

  watch(source, syncAll, { immediate: true })

  return {
    options,
    filterMethod,
    onVisibleChange,
    setSource,
    syncAll,
    labelOf: codeNameLabel,
  }
}
