/** EAN-13 en el navegador, solo para la demostración de la portada. */
const L = ['0001101', '0011001', '0010011', '0111101', '0100011', '0110001', '0101111', '0111011', '0110111', '0001011']
const PARITY = ['LLLLLL', 'LLGLGG', 'LLGGLG', 'LLGGGL', 'LGLLGG', 'LGGLLG', 'LGGGLL', 'LGLGLG', 'LGLGGL', 'LGGLGL']

const invert = (s: string) => s.replace(/[01]/g, (b) => (b === '0' ? '1' : '0'))
const reverse = (s: string) => [...s].reverse().join('')

export function checkDigit(body: string): number {
  const sum = [...body].reduce((acc, d, i) => acc + Number(d) * (i % 2 === 0 ? 1 : 3), 0)
  return (10 - (sum % 10)) % 10
}

export function modules(code: string): string {
  const parity = PARITY[Number(code[0])]
  const left = [...code.slice(1, 7)]
    .map((d, i) => (parity[i] === 'L' ? L[Number(d)] : reverse(invert(L[Number(d)]))))
    .join('')
  const right = [...code.slice(7)].map((d) => invert(L[Number(d)])).join('')
  return `101${left}01010${right}101`
}
