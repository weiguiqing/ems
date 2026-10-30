import { computed, ref } from 'vue'
import { fetchMaterialLabelCpcl, type MaterialLabelCpclPayload } from '@/api/warehouse'

/**
 * 芝柯 CC3 蓝牙打印（CPCL）。
 * 传输优先级：
 * 1) 本机打印桥 http://127.0.0.1:19199（推荐：PDA Chrome）
 * 2) window.EMS_BT / EMS_PRINTER 原生桥
 * 3) HTML5+ plus.android 经典蓝牙 SPP
 * 4) Web Bluetooth BLE（需 HTTPS）
 */
const MAC_KEY = 'ems_zicox_cc3_mac'
const NAME_KEY = 'ems_zicox_cc3_name'
const BRIDGE = 'http://127.0.0.1:19199'
const SPP_UUID = '00001101-0000-1000-8000-00805F9B34FB'
const BLE_SERVICE = '000018f0-0000-1000-8000-00805f9b34fb'
const BLE_CHAR = '00002af1-0000-1000-8000-00805f9b34fb'

export type ZicoxBondedDevice = { address: string; name: string }

declare global {
  interface Window {
    EMS_BT?: {
      listBonded?: () => Promise<ZicoxBondedDevice[]> | ZicoxBondedDevice[]
      connect?: (mac: string) => Promise<void> | void
      disconnect?: () => Promise<void> | void
      write?: (bytes: ArrayBuffer | Uint8Array | number[]) => Promise<void> | void
      isConnected?: () => boolean
    }
    EMS_PRINTER?: Window['EMS_BT']
  }
}

type PlusAndroid = {
  runtimeMainActivity?: () => unknown
  importClass?: (n: string) => unknown
}

type Transport = 'bridge' | 'native' | 'spp' | 'ble' | ''

function plusAndroid(): PlusAndroid | null {
  const w = window as unknown as { plus?: { android?: PlusAndroid } }
  return w.plus?.android || null
}

function b64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64)
  const out = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i)
  return out
}

async function chunkWrite(
  write: (chunk: Uint8Array) => Promise<void>,
  data: Uint8Array,
  chunkSize = 512,
) {
  for (let i = 0; i < data.length; i += chunkSize) {
    await write(data.subarray(i, Math.min(i + chunkSize, data.length)))
    await new Promise((r) => setTimeout(r, 20))
  }
}

async function bridgeFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BRIDGE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
  })
  const data = (await res.json()) as T & { ok?: boolean; error?: string }
  if (!res.ok || (data as { ok?: boolean }).ok === false) {
    throw new Error((data as { error?: string }).error || `桥接失败 ${res.status}`)
  }
  return data
}

export function useZicoxPrinter() {
  const connected = ref(false)
  const connecting = ref(false)
  const printing = ref(false)
  const statusText = ref('未连接芝柯 CC3')
  const deviceName = ref(localStorage.getItem(NAME_KEY) || '')
  const deviceMac = ref(localStorage.getItem(MAC_KEY) || '')
  const bonded = ref<ZicoxBondedDevice[]>([])
  const autoPrint = ref(true)
  const lastError = ref('')
  const transport = ref<Transport>('')

  let sppSocket: { isConnected?: () => boolean; getOutputStream?: () => unknown; close?: () => void } | null =
    null
  let bleChar: {
    writeValue?: (v: BufferSource) => Promise<void>
    writeValueWithoutResponse?: (v: BufferSource) => Promise<void>
  } | null = null
  let bleDevice: { gatt?: { disconnect?: () => void }; addEventListener?: (t: string, fn: () => void) => void } | null =
    null

  const jsBridge = () => window.EMS_BT || window.EMS_PRINTER || null

  const label = computed(() => {
    if (connected.value) {
      const who = deviceName.value || deviceMac.value || 'CC3'
      return `${who} · ${transport.value || '已连接'}`
    }
    return statusText.value
  })

  function persistDevice(mac: string, name: string) {
    deviceMac.value = mac
    deviceName.value = name
    if (mac) localStorage.setItem(MAC_KEY, mac)
    else localStorage.removeItem(MAC_KEY)
    if (name) localStorage.setItem(NAME_KEY, name)
    else localStorage.removeItem(NAME_KEY)
  }

  async function probeLocalBridge(): Promise<boolean> {
    try {
      const ctrl = new AbortController()
      const t = window.setTimeout(() => ctrl.abort(), 600)
      const res = await fetch(`${BRIDGE}/status`, { signal: ctrl.signal, cache: 'no-store' })
      window.clearTimeout(t)
      if (!res.ok) return false
      const data = (await res.json()) as { ok?: boolean; connected?: boolean; mac?: string }
      if (data.connected && data.mac) {
        connected.value = true
        transport.value = 'bridge'
        persistDevice(data.mac, deviceName.value || 'Zicox CC3')
        statusText.value = '已连接（打印桥）'
      }
      return !!data.ok
    } catch {
      return false
    }
  }

  async function listBondedDevices(): Promise<ZicoxBondedDevice[]> {
    if (await probeLocalBridge()) {
      try {
        const data = await bridgeFetch<{ devices: ZicoxBondedDevice[] }>('/devices')
        bonded.value = data.devices || []
        return bonded.value
      } catch {
        /* fall through */
      }
    }
    const b = jsBridge()
    if (b?.listBonded) {
      const list = await b.listBonded()
      bonded.value = Array.isArray(list) ? list : []
      return bonded.value
    }
    const pa = plusAndroid()
    if (!pa?.importClass) {
      bonded.value = []
      return []
    }
    try {
      const BluetoothAdapter = pa.importClass('android.bluetooth.BluetoothAdapter') as {
        getDefaultAdapter: () => {
          isEnabled: () => boolean
          getBondedDevices: () => { toArray: () => unknown[] }
        }
      }
      const adapter = BluetoothAdapter.getDefaultAdapter()
      if (!adapter?.isEnabled()) throw new Error('请先打开 PDA 蓝牙')
      const arr = adapter.getBondedDevices()?.toArray?.() || []
      const out: ZicoxBondedDevice[] = []
      for (const d of arr) {
        pa.importClass?.(d)
        const dev = d as { getName?: () => string; getAddress?: () => string }
        const address = (dev.getAddress?.() || '').toUpperCase()
        if (address) out.push({ address, name: dev.getName?.() || address })
      }
      bonded.value = out
      return out
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : '读取已配对设备失败'
      bonded.value = []
      return []
    }
  }

  async function connectAndroidSpp(mac: string) {
    const pa = plusAndroid()
    if (!pa?.importClass) throw new Error('无原生蓝牙能力')
    const BluetoothAdapter = pa.importClass('android.bluetooth.BluetoothAdapter') as {
      getDefaultAdapter: () => {
        isEnabled: () => boolean
        getRemoteDevice: (m: string) => unknown
        cancelDiscovery?: () => void
      }
    }
    const UUID = pa.importClass('java.util.UUID') as { fromString: (s: string) => unknown }
    const adapter = BluetoothAdapter.getDefaultAdapter()
    if (!adapter?.isEnabled()) throw new Error('请先打开 PDA 蓝牙')
    adapter.cancelDiscovery?.()
    const device = adapter.getRemoteDevice(mac)
    pa.importClass?.(device)
    const uuid = UUID.fromString(SPP_UUID)
    const dev = device as {
      createInsecureRfcommSocketToServiceRecord?: (u: unknown) => unknown
      createRfcommSocketToServiceRecord?: (u: unknown) => unknown
    }
    const socket =
      dev.createInsecureRfcommSocketToServiceRecord?.(uuid) ||
      dev.createRfcommSocketToServiceRecord?.(uuid)
    if (!socket) throw new Error('无法创建蓝牙 Socket')
    pa.importClass?.(socket)
    const sock = socket as {
      connect: () => void
      isConnected?: () => boolean
      getOutputStream?: () => unknown
      close?: () => void
    }
    sock.connect()
    sppSocket = sock
  }

  async function connectBle() {
    const nav = navigator as Navigator & {
      bluetooth?: {
        requestDevice: (opts: unknown) => Promise<{
          name?: string
          gatt?: {
            connect: () => Promise<{
              getPrimaryService: (u: string) => Promise<{
                getCharacteristic: (u: string) => Promise<unknown>
              }>
            }>
            disconnect?: () => void
          }
          addEventListener?: (t: string, fn: () => void) => void
        }>
      }
    }
    if (!nav.bluetooth) {
      throw new Error('请先安装并启动「EMS打印桥」App，或使用支持蓝牙的壳浏览器')
    }
    const device = await nav.bluetooth.requestDevice({
      acceptAllDevices: true,
      optionalServices: [BLE_SERVICE, '0000ff00-0000-1000-8000-00805f9b34fb'],
    })
    bleDevice = device
    device.addEventListener?.('gattserverdisconnected', () => {
      connected.value = false
      statusText.value = '打印机已断开'
      bleChar = null
      transport.value = ''
    })
    const server = await device.gatt!.connect()
    let characteristic: unknown
    try {
      const service = await server.getPrimaryService(BLE_SERVICE)
      characteristic = await service.getCharacteristic(BLE_CHAR)
    } catch {
      const service = await server.getPrimaryService('0000ff00-0000-1000-8000-00805f9b34fb')
      characteristic = await service.getCharacteristic('0000ff02-0000-1000-8000-00805f9b34fb')
    }
    bleChar = characteristic as typeof bleChar
    persistDevice(deviceMac.value || 'BLE', device.name || 'Zicox CC3')
  }

  async function connect(mac?: string, name?: string) {
    const address = (mac || deviceMac.value || '').trim().toUpperCase()
    connecting.value = true
    lastError.value = ''
    statusText.value = '正在连接…'
    try {
      if (await probeLocalBridge()) {
        if (!address) throw new Error('请选择已配对的芝柯 CC3')
        await bridgeFetch('/connect', { method: 'POST', body: JSON.stringify({ mac: address }) })
        persistDevice(address, name || deviceName.value || 'Zicox CC3')
        connected.value = true
        transport.value = 'bridge'
        statusText.value = '已连接（打印桥）'
        return
      }

      const b = jsBridge()
      if (b?.connect) {
        if (!address) throw new Error('请选择已配对的芝柯 CC3')
        await b.connect(address)
        persistDevice(address, name || deviceName.value || 'Zicox CC3')
        connected.value = true
        transport.value = 'native'
        statusText.value = '已连接'
        return
      }

      if (address && plusAndroid()) {
        await connectAndroidSpp(address)
        persistDevice(address, name || deviceName.value || 'Zicox CC3')
        connected.value = true
        transport.value = 'spp'
        statusText.value = '已连接（SPP）'
        return
      }

      await connectBle()
      connected.value = true
      transport.value = 'ble'
      statusText.value = '已连接（BLE）'
    } catch (e) {
      connected.value = false
      transport.value = ''
      const msg = e instanceof Error ? e.message : '连接失败'
      lastError.value = msg
      statusText.value = msg
      throw e
    } finally {
      connecting.value = false
    }
  }

  async function disconnect() {
    try {
      if (transport.value === 'bridge') await bridgeFetch('/disconnect', { method: 'POST', body: '{}' })
    } catch {
      /* */
    }
    try {
      await jsBridge()?.disconnect?.()
    } catch {
      /* */
    }
    try {
      sppSocket?.close?.()
    } catch {
      /* */
    }
    sppSocket = null
    try {
      bleDevice?.gatt?.disconnect?.()
    } catch {
      /* */
    }
    bleChar = null
    bleDevice = null
    connected.value = false
    transport.value = ''
    statusText.value = '未连接芝柯 CC3'
  }

  async function writeBytes(data: Uint8Array) {
    if (transport.value === 'bridge') {
      let binary = ''
      for (let i = 0; i < data.length; i++) binary += String.fromCharCode(data[i])
      const b64 = btoa(binary)
      await bridgeFetch('/print', { method: 'POST', body: JSON.stringify({ b64 }) })
      return
    }
    const b = jsBridge()
    if (b?.write) {
      await b.write(data)
      return
    }
    if (sppSocket?.getOutputStream) {
      const pa = plusAndroid()
      const os = sppSocket.getOutputStream()
      pa?.importClass?.(os)
      const stream = os as { write: (bytes: number[]) => void; flush?: () => void }
      await chunkWrite(async (chunk) => {
        stream.write(Array.from(chunk))
        stream.flush?.()
      }, data)
      return
    }
    if (bleChar) {
      const write = async (chunk: Uint8Array) => {
        if (bleChar?.writeValueWithoutResponse) await bleChar.writeValueWithoutResponse(chunk)
        else if (bleChar?.writeValue) await bleChar.writeValue(chunk)
        else throw new Error('BLE 特征不可写')
      }
      await chunkWrite(write, data, 180)
      return
    }
    throw new Error('打印机未连接')
  }

  async function printLabel(payload: MaterialLabelCpclPayload) {
    if (!connected.value && !jsBridge()?.isConnected?.()) {
      throw new Error('请先连接芝柯 CC3 打印机')
    }
    printing.value = true
    lastError.value = ''
    try {
      const res = await fetchMaterialLabelCpcl(payload)
      await writeBytes(b64ToBytes(res.cpcl_b64))
      statusText.value = `已打印 ${payload.material_code}`
    } catch (e) {
      const msg = e instanceof Error ? e.message : '打印失败'
      lastError.value = msg
      statusText.value = msg
      throw e
    } finally {
      printing.value = false
    }
  }

  return {
    connected,
    connecting,
    printing,
    statusText,
    deviceName,
    deviceMac,
    bonded,
    autoPrint,
    lastError,
    transport,
    label,
    listBondedDevices,
    connect,
    disconnect,
    printLabel,
    persistDevice,
    probeLocalBridge,
  }
}
