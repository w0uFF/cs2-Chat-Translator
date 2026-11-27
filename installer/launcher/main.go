//go:build windows

package main

import (
 "fmt"
 "os"
 "os/exec"
 "path/filepath"
 "syscall"
 "unsafe"
)

func fail(message string) {
 u := syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW")
 title, _ := syscall.UTF16PtrFromString("CS2 Chat Translator")
 body, _ := syscall.UTF16PtrFromString(message)
 u.Call(0, uintptr(unsafe.Pointer(body)), uintptr(unsafe.Pointer(title)), 0x10)
 os.Exit(1)
}

func main() {
 self, err := os.Executable()
 if err != nil { fail("Cannot locate the translator installation.") }
 base := os.Getenv("LOCALAPPDATA")
 if base == "" { fail("Cannot locate local application data.") }
 python := filepath.Join(base,"MultilingualChatPilot","runtime-v19","venv","Scripts","pythonw.exe")
 script := filepath.Join(filepath.Dir(self),"v19_chat.py")
 if _,err = os.Stat(python);err != nil { fail("Translator runtime is missing. Run the graphical installer again to repair it.") }
 if _,err = os.Stat(script);err != nil { fail("Translator application is missing. Run the graphical installer again.") }
 cmd := exec.Command(python,script)
 cmd.Dir = filepath.Dir(self)
 if err = cmd.Start();err != nil { fail(fmt.Sprintf("Cannot start the translator: %v",err)) }
}
