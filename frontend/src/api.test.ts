import {afterEach,describe,expect,it,vi} from "vitest";
import {api,ApiError,errorText} from "./api";

afterEach(()=>vi.unstubAllGlobals());

describe("same-origin API client",()=>{
  it("requests JSON with same-origin credentials",async()=>{
    const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify({ok:true}),{status:200}));
    vi.stubGlobal("fetch",fetch);
    expect(await api("/me")).toEqual({ok:true});
    expect(fetch).toHaveBeenCalledWith("/api/me",{method:"GET",credentials:"same-origin",headers:{},body:undefined});
  });
  it("sets content type and body only when given data",async()=>{
    const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify({ok:true}),{status:200}));
    vi.stubGlobal("fetch",fetch);
    await api("/chats","POST",{kind:"group"});
    expect(fetch).toHaveBeenCalledWith("/api/chats",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:'{"kind":"group"}'});
  });
  it.each([
    [401,{detail:"Please sign in."},"Please sign in."],
    [409,{detail:"Membership changed."},"Membership changed."],
    [422,{detail:[{msg:"Too short"},{msg:"Invalid value"}]},"Too short; Invalid value"],
    [503,{detail:123},"Request failed. Please try again."],
  ] as const)("preserves HTTP %i with a useful error",async(status,body,message)=>{
    vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(JSON.stringify(body),{status})));
    await expect(api("/me")).rejects.toMatchObject({status,message});
  });
  it("handles non-JSON upstream failures",async()=>{
    vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response("<html>502</html>",{status:502})));
    await expect(api("/me")).rejects.toBeInstanceOf(ApiError);
    await expect(api("/me")).rejects.toThrow("Request failed");
  });
  it("does not hide network failure",async()=>{
    vi.stubGlobal("fetch",vi.fn().mockRejectedValue(new Error("Network offline")));
    await expect(api("/me")).rejects.toThrow("Network offline");
  });
  it("provides an error string for unknown exceptions",()=>{
    expect(errorText(new ApiError(403,"Forbidden"))).toBe("Forbidden");
    expect(errorText("unknown")).toBe("Something went wrong.");
  });
});
