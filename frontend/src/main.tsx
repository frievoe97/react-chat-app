import React from "react";
import {createRoot} from "react-dom/client";
import {QueryClient,QueryClientProvider} from "@tanstack/react-query";
import App from "./App";
import {ApiError} from "./api";
import "./styles.css";
const client=new QueryClient({defaultOptions:{queries:{retry:(n,e)=>!(e instanceof ApiError&&e.status<500)&&n<2,staleTime:15000},mutations:{retry:false}}});
createRoot(document.getElementById("root")!).render(<React.StrictMode><QueryClientProvider client={client}><App/></QueryClientProvider></React.StrictMode>);
if("serviceWorker" in navigator && import.meta.env.PROD)navigator.serviceWorker.register("/sw.js").catch(console.error);
