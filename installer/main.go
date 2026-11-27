// Windows x64 test installer for an existing V18 installation. No network or elevation.
package main

import (
 "bufio"
 "bytes"
 "embed"
 "encoding/json"
 "errors"
 "fmt"
 "io/fs"
 "os"
 "os/exec"
 "path/filepath"
 "strings"
)

//go:embed payload/*
var payload embed.FS

type installation struct { Directory string `json:"directory"`; Version int `json:"version"` }

func runtimePath(base string) (string, error) {
 b, err := os.ReadFile(filepath.Join(base,"installation.json")); if err != nil { return "", errors.New("V18 installation not found. Install V18 first.") }
 var info installation
 if err := json.Unmarshal(bytes.TrimPrefix(b, []byte{0xef,0xbb,0xbf}), &info); err != nil || info.Version != 18 || !filepath.IsAbs(info.Directory) { return "", errors.New("Valid V18 installation marker required.") }
 p := filepath.Join(info.Directory,"venv","Scripts","python.exe")
 if _,err := os.Stat(p); err != nil { return "", errors.New("V18 Python environment not found. Repair V18 first.") }
 // Verify pinned package versions, architecture and Tk availability without downloading anything.
 check := "import sys,struct,tkinter,importlib.metadata as m; assert sys.version_info[:2]==(3,11) and struct.calcsize('P')==8; assert m.version('argostranslate')=='1.11.0' and m.version('langdetect')=='1.0.9'"
 c:=exec.Command(p,"-I","-c",check); if out,err:=c.CombinedOutput(); err!=nil { return "",fmt.Errorf("V18 runtime check failed: %v\n%s",err,out) }
 return p,nil
}

func install(base string) (string,error) {
 python,err:=runtimePath(base); if err!=nil {return "",err}
 dest:=filepath.Join(base,"V19-test")
 if _,err=os.Lstat(dest); !os.IsNotExist(err) {return "",errors.New("V19-test already exists. Close V19 and rename that folder before reinstalling; V18 is not affected.")}
 stage,err:=os.MkdirTemp(base,"V19-stage-");if err!=nil{return "",err};defer os.RemoveAll(stage)
 entries,err:=fs.ReadDir(payload,"payload");if err!=nil{return "",err}
 for _,e:=range entries { if e.IsDir(){return "",errors.New("Unexpected payload directory")}; b,err:=payload.ReadFile("payload/"+e.Name());if err!=nil{return "",err};if err=os.WriteFile(filepath.Join(stage,e.Name()),b,0600);err!=nil{return "",err} }
 self,err:=os.Executable();if err!=nil{return "",err}; data,err:=os.ReadFile(self);if err!=nil{return "",err}
 if err=os.WriteFile(filepath.Join(stage,"ChatTranslatorV19.exe"),data,0700);err!=nil{return "",err}
 if err=os.Rename(stage,dest);err!=nil{return "",err}
 // Seed only the separate V19 settings, preserving the original and any existing V19 preferences.
 if data,err:=os.ReadFile(filepath.Join(base,"settings.json"));err==nil {
  f,err:=os.OpenFile(filepath.Join(base,"settings-v19.json"),os.O_WRONLY|os.O_CREATE|os.O_EXCL,0600)
  if err==nil {_,err=f.Write(data);closeErr:=f.Close();if err!=nil||closeErr!=nil{fmt.Println("Warning: could not copy V18 preferences.")}}
 }
 _=python
 return dest,nil
}

func launch(base string) error {
 python,err:=runtimePath(base);if err!=nil{return err}
 self,err:=os.Executable();if err!=nil{return err};dir:=filepath.Dir(self)
 // Start the V19 entry point only; never invoke the legacy V18 launcher or installer.
 pythonw:=filepath.Join(filepath.Dir(python),"pythonw.exe")
 cmd:=exec.Command(pythonw,filepath.Join(dir,"v19_chat.py"));cmd.Dir=dir;return cmd.Start()
}

func main(){
 base:=os.Getenv("LOCALAPPDATA");if base=="" {fmt.Println("LOCALAPPDATA is unavailable.");os.Exit(1)};base=filepath.Join(base,"MultilingualChatPilot")
 self,err:=os.Executable();if err!=nil {fmt.Println(err);os.Exit(1)}
 if strings.EqualFold(filepath.Base(self),"ChatTranslatorV19.exe") {if err=launch(base);err!=nil {fmt.Println(err);fmt.Print("Press Enter to close.");bufio.NewReader(os.Stdin).ReadString('\n');os.Exit(1)};return}
 fmt.Println("Chat Translator V19 - private test setup")
 fmt.Println("Requires working V18 with installed language models. No downloads. No automatic game message delivery. Close V18 before launching V19.")
 fmt.Print("Install separately from V18? [y/N]: ")
 answer,_:=bufio.NewReader(os.Stdin).ReadString('\n');if !strings.EqualFold(strings.TrimSpace(answer),"y"){return}
 dest,err:=install(base);if err!=nil {fmt.Println("Setup failed:",err)}else{fmt.Println("Installed. Run:",filepath.Join(dest,"ChatTranslatorV19.exe"))}
 fmt.Print("Press Enter to close.");bufio.NewReader(os.Stdin).ReadString('\n');if err!=nil{os.Exit(1)}
}
