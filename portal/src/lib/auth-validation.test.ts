import { describe, expect, it } from "vitest"
import { isValidEmail, isValidLoginCode } from "./auth-validation"

describe("isValidEmail", () => {
  it.each([
    "ada@example.com",
    "first.last+tag@sub.example.org",
    "o'neil@example.io",
    "UPPER@EXAMPLE.COM",
  ])("accepts %s", (value) => {
    expect(isValidEmail(value)).toBe(true)
  })

  it.each([
    "",
    "plain",
    "missing-domain@",
    "@example.com",
    ".leading@example.com",
    "double..dot@example.com",
    "trailing.@example.com",
    "no-tld@example",
    "short-tld@example.c",
    "spaces in@example.com",
  ])("rejects %j", (value) => {
    expect(isValidEmail(value)).toBe(false)
  })
})

describe("isValidLoginCode", () => {
  it("accepts exactly six digits", () => {
    expect(isValidLoginCode("012345")).toBe(true)
  })

  it.each([
    "",
    "12345",
    "1234567",
    "12a456",
    " 123456",
  ])("rejects %j", (value) => {
    expect(isValidLoginCode(value)).toBe(false)
  })
})
